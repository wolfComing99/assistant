import requests

def call_chatbot(prompt, server_ip="172.17.4.136", port=8001):
    url = f"http://{server_ip}:{port}/generate"
    headers = {"Content-Type": "application/json"}
    data = {"text": prompt}

    try:
        response = requests.post(url, json=data, headers=headers)
        response.raise_for_status()  # Raise exception for bad status codes
        result = response.json()
        if "response" in result:
            return result["response"]
        elif "error" in result:
            return f"Error: {result['error']}"
        else:
            return "Unexpected response format"
    except requests.exceptions.RequestException as e:
        return f"Request failed: {str(e)}"

if __name__ == "__main__":
    prompt = input("Enter your prompt: ")
    result = call_chatbot(prompt)
    print("Response:", result)