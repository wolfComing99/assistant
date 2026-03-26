"""
机器狗语音系统 v2 — sounddevice + cffi 重构版

核心改动（相对原 PyAudio 版本）：
  1. 使用 sounddevice (基于 cffi 的 PortAudio 绑定) 替代 PyAudio
     - 回调模式录音，彻底消除 stream.read() 阻塞卡死
     - 不再需要专门的录音线程，由 PortAudio 回调线程驱动
     - stream.stop() / stream.start() 即时暂停/恢复，不阻塞
  2. 每次 WebSocket 连接时重新生成 stmid，避免 "service instance invalid"
  3. 重连时先停旧线程、清空队列，再启动新线程
  4. TTS 播放前暂停录音流，播完后恢复，避免 ALSA 设备争用
  5. 收到 API 错误码时主动重连
  6. ws.send 直接 try-except，消除 TOCTOU 竞态

依赖安装：
  pip install sounddevice cffi websocket-client pygame
"""

import json
import base64
import time
import hashlib
import hmac
import websocket
import ssl
import urllib.parse
import threading
import queue
import sys
import os
import signal
import atexit
import glob as glob_mod
import traceback
import str_msgs.msg import String

# sounddevice 使用 cffi 作为 PortAudio 的绑定后端
# 显式导入 cffi 确保其可用；sounddevice 内部自动使用
import cffi  # noqa: F401 — sounddevice 的 PortAudio 绑定依赖

try:
    import sounddevice as sd
    sd.query_devices()
    HAS_SD = True
    print(f"✅ sounddevice {sd.__version__} (PortAudio via cffi) 就绪")
except Exception as e:
    print(f"❌ sounddevice 初始化失败: {e}")
    print("   请安装: pip install sounddevice cffi")
    sys.exit(1)

try:
    import pygame
    # pygame.mixer 延迟初始化，等找到播放设备后再 init
    HAS_AUDIO = True
except ImportError:
    print("⚠️ pygame 未安装，TTS 播放不可用")
    HAS_AUDIO = False
    pygame = None  # 避免后续引用报错

# 音频参数（必须在 _detect_devices() 之前定义）
CHUNK = 1280        # 每次回调的帧数 (1280 / 16000 = 80ms)
CHANNELS = 1
RATE = 16000
DTYPE = 'int16'     # 等价于原 pyaudio.paInt16，16 位有符号整型

# 音频队列最大长度（防止消费者跟不上时内存无限增长）
AUDIO_QUEUE_MAXSIZE = 200

# 严格设备模式：只允许使用指定 USB 设备，不做系统默认回退
STRICT_AUDIO_DEVICE = True


# ==========================================
# 音频设备自动检测
# ==========================================
def find_input_device(keyword):
    """
    按名称关键字查找 sounddevice 录音设备。
    返回设备索引 (int)，找不到返回 None。

    sounddevice 的设备列表来自 PortAudio，包含 ALSA/PulseAudio 的所有设备。
    通过关键字匹配设备名称，不依赖 card 编号（card 编号随 USB 枚举顺序变化）。
    """
    devices = sd.query_devices()
    for idx, dev in enumerate(devices):
        # 只看有输入通道的设备
        if dev['max_input_channels'] > 0 and keyword.lower() in dev['name'].lower():
            return idx
    return None


def find_output_device_alsa(keyword):
    """
    按名称关键字查找 ALSA 播放设备，返回 (card_num, card_id, alsa_device_str)。
    找不到返回 (None, None, None)。

    通过解析 /proc/asound/cards 获取 card 编号和名称的映射。
    """
    try:
        with open('/proc/asound/cards', 'r') as f:
            text = f.read()
        import re
        # 例: 0 [Device         ]: USB-Audio - USB Audio Device
        pattern = re.compile(r"^\s*(\d+)\s+\[([^\]]+)\]:\s+.*$", re.MULTILINE)
        for m in pattern.finditer(text):
            line = m.group(0)
            if keyword.lower() in line.lower():
                card_num = int(m.group(1))
                card_id = m.group(2).strip()
                return card_num, card_id, f"plughw:{card_num},0"
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"⚠️ 解析 /proc/asound/cards 失败: {e}")
    return None, None, None


def _find_pygame_device_name(keyword):
    """
    从 pygame 的设备列表中按关键字查找播放设备名称（pygame 2.x）。
    返回 pygame 设备名(str)，找不到返回 None。
    """
    if pygame is None:
        return None
    try:
        count = pygame.mixer.get_num_audio_devices(False)  # False = output
        print(f"   pygame 检测到 {count} 个播放设备:")
        matched = None
        for i in range(count):
            name = pygame.mixer.get_audio_device_name(i, False)
            marker = ""
            if keyword.lower() in name.lower():
                matched = name
                marker = " ← 匹配"
            print(f"     [{i}] {name}{marker}")
        return matched
    except (AttributeError, pygame.error):
        # pygame 版本不支持设备枚举
        print("   pygame 版本不支持设备枚举，使用 ALSA 环境变量方式")
        return None


# ==========================================
# 音频设备名称关键字（按名称匹配，不依赖 card 编号）
# 录音设备: XFM-DP (讯飞麦克风阵列)
# 播放设备: USB Audio Device
# 如设备名变化，只需改这两个常量
# ==========================================
INPUT_DEVICE_KEYWORD = "XFM"               # 录音设备名称关键字
OUTPUT_DEVICE_KEYWORD = "USB Audio Device"  # 播放设备名称关键字

# ---- 启动时自动检测设备 ----
_INPUT_DEVICE_INDEX = None
_OUTPUT_ALSA_DEVICE = None
_OUTPUT_ALSA_CARD_ID = None
# 标记录音和播放是否在同一张声卡（同卡才需要暂停录音来播放）
_SAME_AUDIO_CARD = False


def _detect_devices(retry_interval_sec=2):
    """
    检测录音和播放设备，将结果存入全局变量。

    在 STRICT_AUDIO_DEVICE=True 时：
    - 若设备不存在或被占用，不退出，持续等待并重试；
    - 只有检测和初始化全部成功后才返回。
    """
    global _INPUT_DEVICE_INDEX, _OUTPUT_ALSA_DEVICE, _OUTPUT_ALSA_CARD_ID, _SAME_AUDIO_CARD, HAS_AUDIO

    attempt = 0
    while True:
        attempt += 1
        print("\n" + "=" * 50)
        print(f"  音频设备检测 (第 {attempt} 次)")
        print("=" * 50)

        # ---- 查找录音设备 ----
        _INPUT_DEVICE_INDEX = find_input_device(INPUT_DEVICE_KEYWORD)
        if _INPUT_DEVICE_INDEX is not None:
            dev_info = sd.query_devices(_INPUT_DEVICE_INDEX)
            print(f"✅ 录音设备: [{_INPUT_DEVICE_INDEX}] {dev_info['name']}")
        else:
            print(f"❌ 未找到包含 '{INPUT_DEVICE_KEYWORD}' 的录音设备")
            print("   可用的录音设备:")
            for idx, dev in enumerate(sd.query_devices()):
                if dev['max_input_channels'] > 0:
                    print(f"     [{idx}] {dev['name']} (输入通道: {dev['max_input_channels']})")
            if STRICT_AUDIO_DEVICE:
                print(f"⏳ 严格设备模式：等待录音设备可用，{retry_interval_sec}s 后重试")
                time.sleep(retry_interval_sec)
                continue

        # ---- 查找播放设备 ----
        output_card_num, _OUTPUT_ALSA_CARD_ID, _OUTPUT_ALSA_DEVICE = find_output_device_alsa(OUTPUT_DEVICE_KEYWORD)
        if _OUTPUT_ALSA_DEVICE is not None:
            print(f"✅ 播放设备: ALSA {_OUTPUT_ALSA_DEVICE} (card_id={_OUTPUT_ALSA_CARD_ID}, 匹配 '{OUTPUT_DEVICE_KEYWORD}')")
        else:
            print(f"❌ 未找到包含 '{OUTPUT_DEVICE_KEYWORD}' 的播放设备")
            if STRICT_AUDIO_DEVICE:
                print(f"⏳ 严格设备模式：等待播放设备可用，{retry_interval_sec}s 后重试")
                time.sleep(retry_interval_sec)
                continue

        # ---- 判断录音和播放是否在同一张声卡 ----
        import re
        input_card_num = None
        if _INPUT_DEVICE_INDEX is not None:
            input_dev_name = sd.query_devices(_INPUT_DEVICE_INDEX)['name']
            hw_match = re.search(r'hw:(\d+)', input_dev_name)
            if hw_match:
                input_card_num = int(hw_match.group(1))

        if input_card_num is not None and output_card_num is not None:
            _SAME_AUDIO_CARD = (input_card_num == output_card_num)
            if _SAME_AUDIO_CARD:
                print(f"⚠️ 录音和播放在同一张声卡 (card {input_card_num})，播放时将暂停录音")
            else:
                print(f"✅ 录音(card {input_card_num}) 和播放(card {output_card_num}) 是不同声卡，互不干扰")
        else:
            _SAME_AUDIO_CARD = True  # 保守策略：无法判断时默认暂停
            print("⚠️ 无法判断声卡关系，播放时将暂停录音（保守策略）")

        # ---- 初始化 pygame ----
        if not HAS_AUDIO:
            print("⚠️ pygame 不可用，跳过播放初始化")
            print("=" * 50 + "\n")
            return

        try:
            # pygame.init() 确保所有子系统就绪
            pygame.init()

            try:
                pygame.mixer.quit()
            except Exception:
                pass

            # 策略1（推荐）：用 pygame 2.x 的 devicename 参数直接指定设备
            pygame_dev_name = _find_pygame_device_name(OUTPUT_DEVICE_KEYWORD)
            if pygame_dev_name is not None:
                pygame.mixer.init(devicename=pygame_dev_name)
                init_info = pygame.mixer.get_init()
                print(f"✅ pygame 播放初始化完成 (devicename='{pygame_dev_name}')")
                if init_info:
                    print(f"   mixer 参数: freq={init_info[0]}, size={init_info[1]}, channels={init_info[2]}")
                print("=" * 50 + "\n")
                return

            # 策略2：ALSA 候选（仅限当前目标 USB 声卡，不回退系统默认）
            # 说明：plughw/hw 往往是独占设备，"Device or resource busy" 常见；
            # 因此仍尝试 dmix/sysdefault，但必须是同一张 CARD。
            alsa_candidates = []
            if output_card_num is not None:
                alsa_candidates.extend([
                    f"plughw:{output_card_num},0",
                    f"hw:{output_card_num},0",
                ])
                if _OUTPUT_ALSA_CARD_ID:
                    alsa_candidates.extend([
                        f"dmix:CARD={_OUTPUT_ALSA_CARD_ID},DEV=0",
                        f"sysdefault:CARD={_OUTPUT_ALSA_CARD_ID}",
                        f"default:CARD={_OUTPUT_ALSA_CARD_ID}",
                    ])
                else:
                    alsa_candidates.extend([
                        f"dmix:CARD={output_card_num},DEV=0",
                        f"sysdefault:CARD={output_card_num}",
                        f"default:CARD={output_card_num}",
                    ])

            last_error = None
            init_ok = False
            for dev in alsa_candidates:
                try:
                    try:
                        pygame.mixer.quit()
                    except Exception:
                        pass
                    os.environ['SDL_AUDIODRIVER'] = 'alsa'
                    os.environ['AUDIODEV'] = dev
                    print(f"   尝试 ALSA 设备: AUDIODEV={dev}")
                    pygame.mixer.init(frequency=RATE, size=-16, channels=CHANNELS)
                    init_info = pygame.mixer.get_init()
                    if init_info:
                        print(f"✅ pygame 播放初始化完成 (AUDIODEV={dev})")
                        print(f"   mixer 参数: freq={init_info[0]}, size={init_info[1]}, channels={init_info[2]}")
                        init_ok = True
                        break
                except Exception as e:
                    last_error = e
                    print(f"   ❌ 失败: {e}")

            if init_ok:
                print("=" * 50 + "\n")
                return

            print(f"❌ pygame 播放初始化失败（所有候选设备均不可用）: {last_error}")
            if STRICT_AUDIO_DEVICE:
                print(f"⏳ 严格设备模式：等待播放设备释放，{retry_interval_sec}s 后重试")
                time.sleep(retry_interval_sec)
                continue

            HAS_AUDIO = False
            print("=" * 50 + "\n")
            return

        except Exception as e:
            print(f"❌ pygame 播放初始化失败: {e}")
            if STRICT_AUDIO_DEVICE:
                print(f"⏳ 严格设备模式：等待设备恢复，{retry_interval_sec}s 后重试")
                time.sleep(retry_interval_sec)
                continue
            HAS_AUDIO = False
            print("=" * 50 + "\n")
            return


_detect_devices()

# ==========================================
# ROS 2 接口封装
# ==========================================
try:
    import rclpy
    from std_msgs.msg import Bool
    from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
    HAS_ROS = True
except ImportError:
    print("⚠️ 未检测到 ROS2 环境，跳过话题发布")
    HAS_ROS = False
# ==========================================

APPID = "8e738b41"
APIKEY = "a97ad5f0578fbc3808e1afa7f8fb7446"
APISECRET = "M2QwMWFjNGI3NTQxMjc5ZGNiNDVlNGQ0"
HOST = "aiui.xf-yun.com"
URI = "/v3/aiint/sos"

# 全局实例引用，用于信号处理
_global_robot_instance = None
_cleanup_done = False
_cleanup_lock = threading.Lock()

# 全局关闭事件
_shutdown_event = threading.Event()

# 强制退出超时（秒）
_FORCE_EXIT_TIMEOUT = 8


def log(msg):
    """日志输出（退出过程中 stdout 可能已关闭，需要异常保护）"""
    try:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)
    except Exception:
        pass


def auth_url():
    gmt = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    sig_origin = f"host: {HOST}\ndate: {gmt}\nGET {URI} HTTP/1.1"
    sig = base64.b64encode(hmac.new(APISECRET.encode(), sig_origin.encode(), hashlib.sha256).digest()).decode()
    auth_origin = f'api_key="{APIKEY}", algorithm="hmac-sha256", headers="host date request-line", signature="{sig}"'
    authorization = base64.b64encode(auth_origin.encode()).decode()
    return f"wss://{HOST}{URI}?authorization={authorization}&date={urllib.parse.quote(gmt)}&host={HOST}"


def get_pers_param():
    return json.dumps({"appid": APPID, "uid": "robot001"}, ensure_ascii=False)


def build_pkg(audio_b64, stmid, status):
    if status == 0:
        return json.dumps({
            "header": {
                "appid": APPID, "sn": "robot001", "status": 0,
                "stmid": stmid, "scene": "main",
                "interact_mode": "continuous",
                "pers_param": get_pers_param()
            },
            "parameter": {
                "iat": {"vgap": 60, "dwa": "wpgs",
                       "iat": {"encoding": "utf8", "compress": "raw", "format": "json"}},
                "nlp": {"nlp": {"encoding": "utf8", "compress": "raw", "format": "json"},
                       "new_session": "false",
                       "prompt":"当你被问到'可以带我去前台'时，回答的内容必须包含'好的，现在带您去前台'，不要多余的其他内容。当问到关于悦华酒店的问题时，特指福州悦华酒店"},
                "tts": {"vcn": "x5_lingfeiyi_flow", "speed": 50, "volume": 50, "pitch": 50,
                       "tts": {"encoding": "lame", "sample_rate": 16000, "channels": 1, "bit_depth": 16}}
            },
            "payload": {
                "audio": {"encoding": "raw", "sample_rate": 16000, "channels": 1,
                         "bit_depth": 16, "status": 0, "audio": audio_b64}
            }
        }, ensure_ascii=False)
    else:
        return json.dumps({
            "header": {
                "appid": APPID, "sn": "robot001", "status": status,
                "stmid": stmid, "scene": "main",
                "interact_mode": "continuous",
                "pers_param": get_pers_param()
            },
            "payload": {
                "audio": {"encoding": "raw", "sample_rate": 16000, "channels": 1,
                         "bit_depth": 16, "status": status, "audio": audio_b64}
            }
        }, ensure_ascii=False)


# ========================ROS2 begin==================================
class AgentState:
    _node = None
    _pub = None
    _ready = False

    @classmethod
    def init(cls):
        if not HAS_ROS:
            print("⚠️ ROS2 不可用，跳过 topic 挂载")
            return
        try:
            if not rclpy.ok():
                rclpy.init()
            cls._node = rclpy.create_node('aiui_voice_agent')
            qos = QoSProfile(
                reliability=ReliabilityPolicy.RELIABLE,
                history=HistoryPolicy.KEEP_LAST,
                depth=1
            )
            cls._pub = cls._node.create_publisher(String, '/agent', qos_profile=qos)
            cls._ready = True
            print("✅ ROS2 话题 /agent 已挂载")
        except Exception as e:
            print(f"❌ ROS2 初始化失败: {e}")
            cls._ready = False

    @classmethod
    def send_string(cls = None, msg = ""):
        if not cls._ready:
            print("⚠️ ROS2 未就绪，无法发送")
            return
        try:
            send_msg = String()
            send_msg.data = msg
            cls._pub.publish(send_msg)
            print(f"✅ 已向 /agent 发送 mag: {send_msg}")
        except Exception as e:
            print(f"❌ ROS 发送异常: {e}")

    @classmethod
    def shutdown(cls):
        if not HAS_ROS:
            return
        try:
            if cls._node is not None:
                cls._node.destroy_node()
                cls._node = None
                log("✅ ROS2 节点已销毁")
        except Exception as e:
            log(f"⚠️ ROS2 节点销毁异常: {e}")
        try:
            if rclpy.ok():
                rclpy.shutdown()
                log("✅ ROS2 已关闭")
        except Exception as e:
            log(f"⚠️ ROS2 关闭异常: {e}")
        cls._ready = False

# =======================ROS2 end================================


def _force_exit_watchdog():
    time.sleep(_FORCE_EXIT_TIMEOUT)
    try:
        print(f"\n[WATCHDOG] 退出超时 ({_FORCE_EXIT_TIMEOUT}s)，强制终止进程！", flush=True)
    except Exception:
        pass
    os._exit(1)


def _global_cleanup():
    global _cleanup_done
    with _cleanup_lock:
        if _cleanup_done:
            return
        _cleanup_done = True

    try:
        watchdog = threading.Thread(target=_force_exit_watchdog, daemon=True, name="ExitWatchdog")
        watchdog.start()
    except Exception:
        pass

    log("🧹 正在执行全局清理...")
    _shutdown_event.set()

    if _global_robot_instance is not None:
        try:
            _global_robot_instance.cleanup()
        except Exception as e:
            log(f"⚠️ Robot 清理异常: {e}")

    try:
        AgentState.shutdown()
    except Exception as e:
        log(f"⚠️ ROS2 清理异常: {e}")

    log("✅ 全局清理完成")


def _signal_handler(signum, frame):
    sig_name = signal.Signals(signum).name if hasattr(signal, 'Signals') else str(signum)
    log(f"📡 收到信号 {sig_name}，正在安全退出...")
    _shutdown_event.set()

    if _global_robot_instance is not None:
        try:
            _global_robot_instance.is_running = False
        except Exception:
            pass
        if _global_robot_instance.ws is not None:
            try:
                _global_robot_instance.ws.close()
            except Exception:
                pass

    _global_cleanup()
    os._exit(0)


class RobotASR:
    def __init__(self):
        # 使用有上限的队列，防止回调线程生产速度 > 发送线程消费速度时内存无限增长
        self.audio_queue = queue.Queue(maxsize=AUDIO_QUEUE_MAXSIZE)
        self.is_running = False
        self.ws = None
        self.stmid = None  # 每次连接时重新生成

        # TTS控制
        self.tts_lock = threading.Lock()
        self.tts_buffer = []
        self.tts_counter = 0
        self.tts_timer = None

        self.current_text = ""
        self.is_speaking = False

        # ========== sounddevice 录音流 ==========
        # 使用 RawInputStream + 回调模式：
        #   - PortAudio 在独立线程中调用回调，无需我们创建录音线程
        #   - 回调中直接将 bytes 放入 audio_queue，零拷贝
        #   - stream.stop() / stream.start() 即时暂停/恢复
        self.record_stream = None
        self._stream_lock = threading.Lock()

        # 录音激活控制（set 时回调才将数据入队）
        self._recording_active = threading.Event()

        # 设备监控线程（轻量级，只负责检测设备故障并重连）
        self._monitor_thread = None
        self._stream_error_flag = threading.Event()  # 回调中设置，监控线程检测

        # 发送线程管理
        self._send_thread = None
        self._send_stop_event = threading.Event()

        # 控制导航
        self.is_navigating = False

        # 标记需要强制重连（收到 service instance invalid 时设置）
        self._need_reconnect = threading.Event()

        # 清理状态保护（幂等）
        self._cleaned_up = False
        self._cleanup_lock = threading.Lock()

        # ====== 运行态探针（用于定位“播放完成后没反应”）======
        self._metrics_lock = threading.Lock()
        now = time.time()
        self.last_audio_enqueue_ts = now   # 最近一次麦克风入队时间
        self.last_send_ts = 0.0            # 最近一次 ws.send 时间
        self.last_recv_ts = 0.0            # 最近一次 on_message 时间
        self.last_play_finish_ts = 0.0     # 最近一次“播放完成”时间
        self.send_count = 0
        self.recv_count = 0
        self.enqueue_count = 0

        # 健康检查线程：自动定位并修复“卡住”
        self._health_thread = None
        self._health_stop_event = threading.Event()

    # ==================== sounddevice 录音流管理 ====================

    def _audio_callback(self, indata, frames, time_info, status):
        """
        sounddevice 音频回调（在 PortAudio 的独立线程中执行）。

        关键约束：
        - 必须快速返回（< 回调周期 80ms），否则会导致音频欠载
        - 不能做任何阻塞操作（不能 print、不能 log、不能 I/O）
        - 使用 put_nowait 入队，满了就丢弃

        相比 PyAudio stream.read() 的优势：
        - 不会阻塞任何 Python 线程
        - PortAudio 管理线程优先级，录音更稳定
        - 无需手动处理 overflow（status 会报告）
        """
        if status:
            # 只设标志，不在回调中做任何 I/O
            self._stream_error_flag.set()

        if self._recording_active.is_set() and not self.is_speaking:
            try:
                # indata 是 cffi buffer，转为 bytes 入队
                self.audio_queue.put_nowait(bytes(indata))
                with self._metrics_lock:
                    self.last_audio_enqueue_ts = time.time()
                    self.enqueue_count += 1
            except queue.Full:
                pass  # 队列满则丢弃当前帧，不阻塞回调

    def _safe_queue_size(self):
        try:
            return self.audio_queue.qsize()
        except Exception:
            return -1

    def _safe_ws_connected(self):
        try:
            return bool(self.ws and self.ws.sock and self.ws.sock.connected)
        except Exception:
            return False

    def _state_snapshot(self):
        with self._stream_lock:
            stream_active = bool(self.record_stream is not None and self.record_stream.active)
        with self._metrics_lock:
            now = time.time()
            enqueue_idle = now - self.last_audio_enqueue_ts if self.last_audio_enqueue_ts else -1
            send_idle = now - self.last_send_ts if self.last_send_ts else -1
            recv_idle = now - self.last_recv_ts if self.last_recv_ts else -1
            play_idle = now - self.last_play_finish_ts if self.last_play_finish_ts else -1
            send_count = self.send_count
            recv_count = self.recv_count
            enqueue_count = self.enqueue_count
        return {
            "recording_active": self._recording_active.is_set(),
            "is_speaking": self.is_speaking,
            "stream_active": stream_active,
            "send_thread_alive": bool(self._send_thread and self._send_thread.is_alive()),
            "ws_connected": self._safe_ws_connected(),
            "queue_size": self._safe_queue_size(),
            "enqueue_idle": enqueue_idle,
            "send_idle": send_idle,
            "recv_idle": recv_idle,
            "play_idle": play_idle,
            "enqueue_count": enqueue_count,
            "send_count": send_count,
            "recv_count": recv_count,
        }

    def _log_state(self, title):
        s = self._state_snapshot()
        log(
            f"{title} | rec_active={s['recording_active']} stream_active={s['stream_active']} "
            f"speak={s['is_speaking']} send_alive={s['send_thread_alive']} ws={s['ws_connected']} "
            f"q={s['queue_size']} idle(enq/send/recv/play)="
            f"{s['enqueue_idle']:.1f}/{s['send_idle']:.1f}/{s['recv_idle']:.1f}/{s['play_idle']:.1f}s "
            f"cnt(enq/send/recv)={s['enqueue_count']}/{s['send_count']}/{s['recv_count']}"
        )

    def _health_watchdog(self):
        """
        健康检查线程：
        - 每 2 秒检查一次状态，定位卡点（录音 / 发送 / WebSocket）
        - 发现异常时先局部自愈，失败再触发重连
        """
        while not _shutdown_event.is_set() and not self._health_stop_event.is_set():
            time.sleep(2.0)
            if not self.is_running:
                continue

            s = self._state_snapshot()

            # 仅在“刚播放完成后”的窗口里做强检查（减少误报）
            if s["play_idle"] < 0 or s["play_idle"] > 12:
                continue

            # A. 录音层卡住：应该在录音，但没有入队
            if s["recording_active"] and not s["is_speaking"] and s["enqueue_idle"] > 3:
                if not s["stream_active"]:
                    log("🩺 健康检查: 录音流未活跃，尝试恢复录音流")
                    self._resume_recording_stream()
                    continue

            # B. 发送层卡住：有数据入队，但发送线程没工作
            if s["queue_size"] > 5 and (not s["send_thread_alive"]):
                log("🩺 健康检查: 发送线程未运行但队列有数据，重启发送线程")
                if self._safe_ws_connected():
                    self._stop_send_thread()
                    self._start_send_thread(self.ws)
                else:
                    log("🩺 健康检查: ws 未连接，触发重连")
                    self._need_reconnect.set()
                    try:
                        if self.ws is not None:
                            self.ws.close()
                    except Exception:
                        pass
                continue

            # C. 云端层卡住：持续发送但长时间无接收
            # send_idle 小 + recv_idle 大，说明上行通但下行/会话异常
            if s["send_idle"] >= 0 and s["send_idle"] < 2 and s["recv_idle"] > 8:
                log("🩺 健康检查: 持续发送但无服务端回包，触发重连")
                self._need_reconnect.set()
                try:
                    if self.ws is not None:
                        self.ws.close()
                except Exception:
                    pass

        log("🩺 健康检查线程已退出")

    def init_audio_stream(self):
        """
        初始化 sounddevice 录音流（回调模式）。

        使用 sd.RawInputStream：
        - 回调直接给 bytes（cffi buffer），无需 numpy
        - 比 sd.InputStream 更轻量
        """
        with self._stream_lock:
            if self.record_stream is not None:
                # 流已存在，确保它处于活跃状态
                # （可能被 TTS 暂停后未恢复，如断连重连场景）
                if not self.record_stream.active:
                    try:
                        self.record_stream.start()
                        log("🎙️ 录音流已恢复 (从暂停状态)")
                    except Exception as e:
                        log(f"⚠️ 恢复录音流失败，尝试重建: {e}")
                        try:
                            self.record_stream.close()
                        except Exception:
                            pass
                        self.record_stream = None
                        # 不 return，继续走下面的新建逻辑
                else:
                    log("🎙️ 录音流已在运行中")
                    return

            # 新建录音流
            # 每次创建时重新查找设备（应对 USB 热插拔导致索引变化）
            dev_idx = find_input_device(INPUT_DEVICE_KEYWORD)
            if dev_idx is not None:
                dev_name = sd.query_devices(dev_idx)['name']
                log(f"🎙️ 使用录音设备: [{dev_idx}] {dev_name}")
            else:
                if STRICT_AUDIO_DEVICE:
                    raise RuntimeError(
                        f"严格设备模式：未找到录音设备关键字 '{INPUT_DEVICE_KEYWORD}'，拒绝使用默认设备"
                    )
                dev_idx = None
                log("⚠️ 未找到指定录音设备，使用系统默认")

            try:
                self.record_stream = sd.RawInputStream(
                    samplerate=RATE,
                    blocksize=CHUNK,
                    channels=CHANNELS,
                    dtype=DTYPE,
                    device=dev_idx,
                    callback=self._audio_callback,
                )
                self.record_stream.start()
                self._stream_error_flag.clear()
                log("🎙️ 麦克风已连接 (sounddevice RawInputStream 回调模式)")
            except Exception as e:
                log(f"❌ 麦克风初始化失败: {e}")
                if self.record_stream is not None:
                    try:
                        self.record_stream.close()
                    except Exception:
                        pass
                    self.record_stream = None
                raise

    def _close_audio_stream(self):
        """
        安全关闭 sounddevice 录音流（线程安全、幂等）。

        sounddevice 的优势：
        - stream.close() 不会像 PyAudio 那样卡在 ALSA 锁上
        - 无需额外的 terminate() 调用
        - 回调会自动停止，不存在"回调还在跑但流已关"的竞态
        """
        with self._stream_lock:
            stream = self.record_stream
            self.record_stream = None

        if stream is not None:
            try:
                stream.stop()
                log("✅ 录音流已停止")
            except Exception as e:
                log(f"⚠️ 停止录音流异常: {e}")
            try:
                stream.close()
                log("✅ 录音流已关闭")
            except Exception as e:
                log(f"⚠️ 关闭录音流异常: {e}")

    def _pause_recording_stream(self):
        """
        TTS 播放前暂停录音流，避免 ALSA 设备争用。

        sounddevice 的 stream.stop() 是非阻塞的，
        比 PyAudio 的 stop_stream() 更可靠，不会卡死。
        """
        with self._stream_lock:
            stream = self.record_stream
        if stream is not None:
            try:
                if stream.active:
                    stream.stop()
            except Exception as e:
                log(f"⚠️ 暂停录音流异常: {e}")

    def _resume_recording_stream(self):
        """TTS 播放完毕后恢复录音流"""
        with self._stream_lock:
            stream = self.record_stream
        if stream is not None:
            try:
                if not stream.active:
                    stream.start()
                    self._stream_error_flag.clear()
            except Exception as e:
                log(f"⚠️ 恢复录音流异常: {e}")

    def _device_monitor(self):
        """
        设备监控线程（轻量级）：
        - 检测回调中报告的音频错误（overrun/underrun/device lost）
        - 尝试重启录音流
        - 替代原来 record_forever 中的错误恢复逻辑

        sounddevice 的回调不能做 I/O，所以错误处理委托给此线程。
        """
        while not _shutdown_event.is_set():
            # 等待错误信号，或每 5 秒定期检查
            self._stream_error_flag.wait(timeout=5.0)

            if _shutdown_event.is_set():
                break

            if self._stream_error_flag.is_set():
                self._stream_error_flag.clear()
                log("⚠️ 检测到录音流异常，检查设备状态...")

                with self._stream_lock:
                    stream = self.record_stream

                # 检查流是否还活着
                if stream is not None and not stream.active:
                    log("🔄 录音流已停止，尝试重启...")
                    self._close_audio_stream()
                    time.sleep(0.5)
                    if not _shutdown_event.is_set():
                        try:
                            self.init_audio_stream()
                            log("✅ 录音流已重启")
                        except Exception as e:
                            log(f"❌ 录音流重启失败: {e}，2秒后重试")
                            time.sleep(2)

        log("📡 设备监控线程已退出")

    # ==================== 会话管理 ====================

    def _new_session(self):
        """
        每次 WebSocket 连接成功后调用，重置会话状态。
        - 生成新的 stmid
        - 清空音频队列中的旧数据
        - 重置文本状态
        """
        self.stmid = f"robot-{int(time.time() * 1000)}"
        self._clear_audio_queue()
        self.current_text = ""
        self._need_reconnect.clear()
        log(f"🔄 新会话已建立, stmid={self.stmid}")

    def _clear_audio_queue(self):
        """清空音频队列，防止旧数据污染新会话"""
        count = 0
        try:
            while not self.audio_queue.empty():
                self.audio_queue.get_nowait()
                count += 1
        except Exception:
            pass
        if count > 0:
            log(f"🗑️ 已清空队列中 {count} 个旧音频帧")

    # ==================== 发送线程管理 ====================

    def _stop_send_thread(self):
        """优雅停止旧的发送线程"""
        self._send_stop_event.set()
        if self._send_thread is not None and self._send_thread.is_alive():
            log("⏳ 等待旧发送线程退出...")
            self._send_thread.join(timeout=2)
            if self._send_thread.is_alive():
                log("⚠️ 旧发送线程未能及时退出")
        self._send_thread = None

    def _start_send_thread(self, ws):
        """启动新的发送线程"""
        self._send_stop_event = threading.Event()
        self._send_thread = threading.Thread(
            target=self.send_forever, args=(ws,), name="SendThread", daemon=True
        )
        self._send_thread.start()

    # ==================== 发送线程 ====================

    def send_forever(self, ws):
        """
        发送线程：持续从队列取音频数据并发送到 WebSocket。

        改进：
        - 使用独立的 _send_stop_event 控制退出
        - ws.send 直接 try-except，消除 TOCTOU 竞态
        - 收到 _need_reconnect 信号后主动退出
        """
        is_first = True
        stop_event = self._send_stop_event

        while not _shutdown_event.is_set() and not stop_event.is_set():
            if self._need_reconnect.is_set():
                log("📤 发送线程检测到重连信号，退出")
                break

            try:
                data = self.audio_queue.get(timeout=0.5)
                audio_b64 = base64.b64encode(data).decode()

                status_code = 0 if is_first else 1
                pkg = build_pkg(audio_b64, self.stmid, status_code)
                is_first = False

                try:
                    ws.send(pkg)
                    with self._metrics_lock:
                        self.last_send_ts = time.time()
                        self.send_count += 1
                except (websocket.WebSocketConnectionClosedException,
                        BrokenPipeError, OSError):
                    log("📤 WebSocket 已断开，发送线程退出")
                    break

            except queue.Empty:
                continue
            except Exception as e:
                if _shutdown_event.is_set() or stop_event.is_set():
                    break
                log(f"发送错误: {e}")
                time.sleep(0.5)

        log("📤 发送线程已安全退出")

    # ==================== TTS 播放 ====================

    def stop_speaking(self):
        """打断AI说话"""
        if self.is_speaking:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass
            self.is_speaking = False
            with self.tts_lock:
                self.tts_buffer = []
            if _SAME_AUDIO_CARD:
                self._resume_recording_stream()
            log("🛑 打断播放，立即监听")

    def play_buffered_tts(self):
        """播放TTS音频"""
        with self.tts_lock:
            if not self.tts_buffer:
                return

            try:
                sorted_tts = sorted(self.tts_buffer, key=lambda x: x["seq"])
                mp3_data = b"".join([c["data"] for c in sorted_tts])
                self.tts_buffer = []

                if not mp3_data:
                    log("⚠️ TTS 缓冲区合并后为空，跳过播放")
                    return

                self.tts_counter += 1
                filename = f"reply_{self.tts_counter:03d}.mp3"

                with open(filename, "wb") as f:
                    f.write(mp3_data)

                log(f"📝 TTS 音频已写入 {filename} ({len(mp3_data)} bytes)")

                if not HAS_AUDIO:
                    log("⚠️ HAS_AUDIO=False，无法播放")
                    return

                self.is_speaking = True

                # 只有录音和播放在同一张声卡时才需要暂停录音
                if _SAME_AUDIO_CARD:
                    self._pause_recording_stream()

                try:
                    # 验证 mixer 状态
                    init_info = pygame.mixer.get_init()
                    if not init_info:
                        log("❌ pygame.mixer 未初始化，无法播放！")
                        self.is_speaking = False
                        return

                    pygame.mixer.music.load(filename)
                    pygame.mixer.music.play()
                    log(f"🔊 AI回答 (#{self.tts_counter}, {len(mp3_data)} bytes, mixer={init_info})")
                except Exception as e:
                    log(f"❌ 播放启动失败: {e}")
                    self.is_speaking = False
                    if _SAME_AUDIO_CARD:
                        self._resume_recording_stream()
                    return

                def wait_finish():
                    try:
                        while pygame.mixer.music.get_busy() and self.is_speaking:
                            time.sleep(0.1)
                    except Exception:
                        pass
                    finally:
                        self.is_speaking = False
                        if _SAME_AUDIO_CARD:
                            self._resume_recording_stream()
                        with self._metrics_lock:
                            self.last_play_finish_ts = time.time()
                        log(f"🔊 播放完成 (#{self.tts_counter})")
                        self._log_state("📊 播放后状态")

                threading.Thread(target=wait_finish, daemon=True).start()

            except Exception as e:
                log(f"播放错误: {e}")
                traceback.print_exc()
                self.is_speaking = False
                if _SAME_AUDIO_CARD:
                    self._resume_recording_stream()

    def schedule_play(self):
        if self.tts_timer:
            self.tts_timer.cancel()
        self.tts_timer = threading.Timer(0.2, self.play_buffered_tts)
        self.tts_timer.start()

    # ==================== WebSocket 回调 ====================

    def on_message(self, ws, message):
        try:
            with self._metrics_lock:
                self.last_recv_ts = time.time()
                self.recv_count += 1
            resp = json.loads(message)
            hdr = resp.get("header", {})

            error_code = hdr.get("code", 0)
            if error_code != 0:
                error_msg = hdr.get("message", "未知错误")
                log(f"API错误 [{error_code}]: {error_msg}")

                if any(keyword in str(error_msg).lower() for keyword in
                       ["session", "expired"]):
                    log("⚠️ 服务实例无效，触发重连...")
                    self._need_reconnect.set()
                    try:
                        ws.close()
                    except Exception:
                        pass
                return

            payload = resp.get("payload", {})

            # 语音识别结果
            if "iat" in payload and not self.is_speaking:
                try:
                    iat_data = json.loads(base64.b64decode(payload["iat"]["text"]))
                    if "ws" in iat_data:
                        text = "".join([w["cw"][0]["w"] for w in iat_data["ws"] if w["cw"]])
                        if text:
                            if text != self.current_text:
                                self.current_text = text
                                if len(text) > 1 and self.is_speaking:
                                    self.stop_speaking()
                                print(f"\r👤 用户: {text}", end="", flush=True)
                            if iat_data.get("ls", False):
                                print()
                except Exception:
                    pass

            # NLP 回答
            if "nlp" in payload and "text" in payload["nlp"]:
                try:
                    text = base64.b64decode(payload["nlp"]["text"]).decode('utf-8')
                    print(text)
                    msg = ""
                    if "前台" in text:
                        log(f"AI: {text}")
                        self.is_navigating = True
                        msg = "前台"
                    elif "电梯" in text:
                        log(f"AI: {text}")
                        self.is_navigating = True
                        msg = "电梯"
                    if self.is_navigating:
                        print("正在导航")
                        AgentState.send_string(msg)
                        print(f"🐕 机器狗正在导航 (Topic: /agent -> msg) {msg}")
                except Exception:
                    pass

            # TTS 音频接收
            if "tts" in payload:
                try:
                    tts_data = payload["tts"]
                    seq = tts_data.get("seq", 0)
                    audio_b64 = tts_data.get("audio", "")

                    if audio_b64:
                        audio_bytes = base64.b64decode(audio_b64)
                        if audio_bytes:
                            with self.tts_lock:
                                self.tts_buffer.append({"seq": seq, "data": audio_bytes})
                            self.schedule_play()
                except Exception as e:
                    log(f"TTS数据错误: {e}")

            if hdr.get("status") == 2:
                if self.tts_timer:
                    self.tts_timer.cancel()
                self.play_buffered_tts()

        except Exception as e:
            log(f"消息处理异常: {e}")

    def on_open(self, ws):
        log("✅ 服务器已连接")

        # 每次连接生成新的 stmid + 清空旧队列
        self._new_session()
        self.is_running = True

        # 确保旧发送线程已停止
        self._stop_send_thread()

        # 确保录音流正在运行（首次连接时初始化，重连时确保从暂停恢复）
        try:
            self.init_audio_stream()
        except Exception:
            log("❌ 麦克风初始化失败")

        # 双重保障：即使 init_audio_stream 内部恢复失败，再尝试一次显式恢复
        # 覆盖场景：TTS 暂停录音 → 断连 → 重连时 stream 仍为 stopped
        self._resume_recording_stream()

        # 确保设备监控线程在运行
        if self._monitor_thread is None or not self._monitor_thread.is_alive():
            self._monitor_thread = threading.Thread(
                target=self._device_monitor, name="DeviceMonitor", daemon=True
            )
            self._monitor_thread.start()

        # 激活录音数据入队
        self._recording_active.set()

        # 启动新的发送线程
        self._start_send_thread(ws)

        # 启动健康检查线程（仅启动一次）
        if self._health_thread is None or not self._health_thread.is_alive():
            self._health_stop_event.clear()
            self._health_thread = threading.Thread(
                target=self._health_watchdog, name="HealthWatchdog", daemon=True
            )
            self._health_thread.start()

        # 验证录音状态
        with self._stream_lock:
            stream = self.record_stream
        if stream is not None and stream.active:
            log("🚀 系统就绪！录音流: 活跃 ✅ | 数据入队: 已激活 ✅")
        else:
            log("⚠️ 系统就绪，但录音流未活跃！请检查麦克风设备")

    def on_close(self, ws, code, msg):
        log(f"🔌 连接断开 (code={code}, msg={msg})")
        self._recording_active.clear()
        self._send_stop_event.set()
        self._log_state("📊 断开时状态")

    def on_error(self, ws, error):
        log(f"⚠️ WebSocket错误: {error}")

    # ==================== 资源清理 ====================

    def cleanup(self):
        """安全释放所有资源（幂等操作）"""
        with self._cleanup_lock:
            if self._cleaned_up:
                return
            self._cleaned_up = True

        log("🧹 正在释放资源...")

        # ---- 第一步：停止所有工作 ----
        self.is_running = False
        self._recording_active.clear()
        self._send_stop_event.set()
        self._health_stop_event.set()
        self._stream_error_flag.set()  # 唤醒监控线程使其退出
        _shutdown_event.set()

        # 等待发送线程退出
        if self._send_thread is not None and self._send_thread.is_alive():
            self._send_thread.join(timeout=2)

        # 等待监控线程退出
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=2)

        # 等待健康检查线程退出
        if self._health_thread is not None and self._health_thread.is_alive():
            self._health_thread.join(timeout=2)

        # ---- 第二步：取消 TTS 定时器 ----
        if self.tts_timer is not None:
            try:
                self.tts_timer.cancel()
                self.tts_timer = None
            except Exception:
                pass

        # ---- 第三步：停止 pygame 播放 ----
        if HAS_AUDIO:
            try:
                pygame.mixer.music.stop()
                log("✅ pygame 播放已停止")
            except Exception:
                pass
            try:
                pygame.mixer.quit()
                log("✅ pygame mixer 已关闭")
            except Exception:
                pass

        # ---- 第四步：安全关闭 sounddevice 录音流 ----
        # sounddevice 的 close() 比 PyAudio 更可靠，不会卡在 ALSA 锁上
        self._close_audio_stream()

        # ---- 第五步：关闭 WebSocket ----
        if self.ws is not None:
            try:
                self.ws.close()
                log("✅ WebSocket 已关闭")
            except Exception:
                pass
            self.ws = None

        # ---- 第六步：清空音频队列 ----
        self._clear_audio_queue()

        # ---- 第七步：清理临时 MP3 文件 ----
        try:
            tmp_files = glob_mod.glob("reply_*.mp3")
            for f in tmp_files:
                try:
                    os.remove(f)
                except Exception:
                    pass
            if tmp_files:
                log(f"✅ 已清理 {len(tmp_files)} 个临时音频文件")
        except Exception:
            pass

        log("✅ 所有资源已安全释放")

    def __del__(self):
        try:
            if not self._cleaned_up:
                self._close_audio_stream()
        except Exception:
            pass

    # ==================== 主循环 ====================

    def run(self):
        log("🔌 正在连接云端...")

        reconnect_delay = 1
        max_reconnect_delay = 30

        while not _shutdown_event.is_set():
            try:
                self._need_reconnect.clear()

                self.ws = websocket.WebSocketApp(
                    auth_url(),
                    on_open=self.on_open,
                    on_message=self.on_message,
                    on_error=self.on_error,
                    on_close=self.on_close
                )

                self.ws.run_forever(sslopt={"cert_reqs": ssl.CERT_NONE})

                if _shutdown_event.is_set():
                    break

                if self._need_reconnect.is_set():
                    log("🔄 服务实例无效，立即重连...")
                    reconnect_delay = 1
                    time.sleep(0.5)
                    continue

                log(f"⚠️ 连接断开，{reconnect_delay}秒后重连...")
                time.sleep(reconnect_delay)
                reconnect_delay = min(reconnect_delay * 2, max_reconnect_delay)

            except KeyboardInterrupt:
                log("⌨️ 用户中断，正在安全退出...")
                break
            except Exception as e:
                if _shutdown_event.is_set():
                    break
                log(f"⚠️ 连接异常: {e}, {reconnect_delay}秒后重连...")
                time.sleep(reconnect_delay)
                reconnect_delay = min(reconnect_delay * 2, max_reconnect_delay)

        self.cleanup()


if __name__ == "__main__":
    print("=" * 60)
    print("机器狗语音系统 v2 — sounddevice/cffi 重构版")
    print("=" * 60)

    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)

    if hasattr(signal, 'SIGHUP'):
        signal.signal(signal.SIGHUP, _signal_handler)
    if hasattr(signal, 'SIGQUIT'):
        signal.signal(signal.SIGQUIT, _signal_handler)
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, _signal_handler)

    atexit.register(_global_cleanup)

    AgentState.init()

    try:
        robot = RobotASR()
        _global_robot_instance = robot
        robot.run()
    except KeyboardInterrupt:
        log("⌨️ 用户中断")
    except SystemExit:
        pass
    except Exception as e:
        log(f"❌ 未预期异常: {e}")
        traceback.print_exc()
    finally:
        _global_cleanup()

    try:
        print("\n已安全退出")
    except Exception:
        pass
