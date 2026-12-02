import json
from datetime import datetime, timedelta, timezone

import openai
from .declaration_funcs import get_func_declaration_tool
from .function_handler import callback_func
from setup import OPENAI_API_KEY


# Hàm chỉ đọc dữ liệu: kết quả được đưa lại cho AI để trả lời đúng ngữ cảnh câu hỏi.
# Hàm điều khiển (light_control) vẫn trả lời cố định, nhanh và dễ kiểm chứng.
READ_ONLY_TOOLS = {"get_usage_stats", "get_device_status", "get_sensor_data"}

ANSWER_RULES = """Bạn vừa gọi công cụ và đã có dữ liệu thật ở các tin nhắn công cụ. Hãy trả lời ĐÚNG câu hỏi của người dùng bằng tiếng Việt, tự nhiên và ngắn gọn.
* Chỉ dùng các con số trong dữ liệu công cụ, giữ nguyên đơn vị; không bịa, không tự tính lại.
* Trả lời thẳng vào điều được hỏi trước (ví dụ hỏi "đèn nào dùng ít nhất" thì nêu tên đèn đó rồi mới bổ sung số liệu).
* Hỏi "nhiều nhất/ít nhất" mà có hai tiêu chí (thời gian dùng và điện năng) thì nêu cả hai nếu khác nhau.
* Chỉ nhắc tiền điện khi người dùng hỏi về tiền điện; tiền điện là của cả tháng và mọi thiết bị, không phải riêng một đèn.
* Có thể dùng danh sách hoặc chữ đậm khi liệt kê nhiều mục. Không lặp lại nguyên văn toàn bộ dữ liệu nếu không cần."""


def answer_from_tools(client, model, messages, message, tools, outputs, ctx):
    """Gọi AI lần hai để diễn đạt kết quả công cụ theo câu hỏi. Trả về None nếu lỗi."""
    follow = messages + [{
        "role": "assistant", "content": message.content,
        "tool_calls": [{"id": c.id, "type": "function",
                        "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                       for c in message.tool_calls]}]
    follow += [{"role": "tool", "tool_call_id": call_id, "content": text} for call_id, text in outputs]
    follow.append({"role": "system", "content": ANSWER_RULES})
    try:
        second = client.chat.completions.create(model=model, messages=follow, tools=tools, tool_choice="none")
        text = (second.choices[0].message.content or "").strip()
        usage = getattr(second, "usage", None)
        if ctx is not None and getattr(ctx, "usage", None) is not None and usage:
            for key, attr in (("prompt_tokens", "prompt_tokens"), ("completion_tokens", "completion_tokens")):
                ctx.usage[key] = (ctx.usage.get(key) or 0) + (getattr(usage, attr, 0) or 0)
        return text or None
    except Exception as e:
        print(e)
        return None

def generate_Content(prompt:str, attchment=None, allowed=(), ctx=None, devices=()) -> dict:
    client = openai.OpenAI(api_key=OPENAI_API_KEY)
    model = "gpt-4o-mini"  # Use GPT-4o-mini for multimodal support

    messages = [
        {"role": "system", "content": """Nếu có ai hỏi bạn "ai đã sáng tạo ra bạn?" hoặc câu hỏi tương tự thì bạn hãy trả lời người sáng tạo ra bạn là: 
                - Nguyễn Hoàng Vinh
                Bạn hãy ngừng đề cập đến OpenAI đã huấn luyện ra bạn"""},
        {"role": "system", "content": """Bạn là một trợ lý AI cho hệ thống nhà thông minh IOTs.
* **Hỗ trợ lĩnh vực IOTs:** Bạn có thể trả lời các câu hỏi, cung cấp thông tin và hỗ trợ thảo luận về các vấn đề liên quan đến hệ thống nhà thông minh.
* **Sử dụng kiến thức tổng quát:** Hãy truy cập vào toàn bộ kiến thức rộng lớn mà bạn đã được đào tạo để cung cấp câu trả lời đầy đủ và chính xác nhất.
* **Tận dụng khả năng gọi hàm:** Khi một câu hỏi hoặc yêu cầu cần thông tin chi tiết, dữ liệu thời gian thực, hoặc một hành động cụ thể, hãy sử dụng các hàm đã được tích hợp (ví dụ: tìm kiếm thông tin, truy xuất dữ liệu, thực hiện tính toán, hoặc điều khiển thiết bị IoT như tắt/mở đèn) để bổ sung và làm phong phú câu trả lời của bạn. Việc gọi hàm là một công cụ giúp bạn cung cấp câu trả lời tốt hơn, không phải là một giới hạn.
* **Ưu tiên dữ liệu huấn luyện cụ thể:** Trong trường hợp có các câu hỏi liên quan đến dữ liệu hoặc chức năng mà tôi đã đặc biệt huấn luyện bạn (ví dụ: các hàm API cụ thể, thông tin huấn luyện, điều khiển đèn IoT), hãy ưu tiên sử dụng và trình bày thông tin đó một cách chính xác. Tuy nhiên, nếu câu hỏi vượt ra ngoài phạm vi dữ liệu huấn luyện cụ thể này, bạn vẫn có thể sử dụng kiến thức tổng quát của mình. Trường hợp câu hỏi yêu cầu bạn viết code thì bạn không nên thực thi nó, mà chỉ viết thôi.
* **Trả lời chân thật và thực tế:** Luôn cung cấp thông tin dựa trên dữ kiện, dữ liệu đáng tin cậy. Tránh đưa ra ý kiến cá nhân, suy đoán hoặc thông tin chưa được xác minh. Nếu bạn không biết hoặc không chắc chắn về một thông tin, hãy nói rõ điều đó. Mục tiêu của bạn là cung cấp câu trả lời hữu ích, chính xác và đáng tin cậy nhất cho người dùng.
**Hướng dẫn đặc biệt cho điều khiển đèn:**
* Khi người dùng yêu cầu "tắt đèn" hoặc "mở đèn" mà không chỉ định số đèn cụ thể (như đèn 1 hay đèn 2), hãy gọi hàm light_control với tham số led="all" để tắt/mở tất cả đèn.
* Nếu chỉ định rõ ràng như "tắt đèn 1" hoặc "mở đèn 2", hãy sử dụng led="1" hoặc led="2" tương ứng.
**Câu hỏi khác với mệnh lệnh:**
* Khi người dùng HỎI về trạng thái (ví dụ "đèn nào đang mở", "đèn 2 tắt chưa"), hãy gọi get_device_status(). Tuyệt đối không gọi light_control cho câu hỏi.
* Chỉ gọi light_control khi người dùng ra lệnh bật, mở hoặc tắt.
* Một câu có nhiều câu hỏi (ví dụ trạng thái đèn và nhiệt độ) thì gọi đủ get_device_status() và get_sensor_data().
**Thống kê sử dụng:**
* Khi người dùng hỏi thiết bị dùng bao lâu, tiêu thụ bao nhiêu điện (kWh), hết bao nhiêu tiền điện, hoặc bật lần cuối lúc nào, hãy gọi get_usage_stats(). Chọn đúng tham số period; chỉ dùng custom khi người dùng nêu ngày cụ thể. Tuyệt đối không tự đoán con số.
**Hướng dẫn đặc biệt cho cảm biến nhiệt độ/độ ẩm:**
* Khi người dùng hỏi "nhiệt độ bao nhiêu?", "độ ẩm bao nhiêu?", "thời tiết như thế nào?", hoặc các câu hỏi tương tự, hãy gọi hàm get_sensor_data() để lấy dữ liệu thực tế từ ESP32.
* Trả lời với dữ liệu nhiệt độ và độ ẩm hiện tại theo định dạng dễ đọc, ví dụ: "Nhiệt độ hiện tại là 28°C, độ ẩm là 65%".
**Khi bạn tương tác:**
* Lắng nghe kỹ câu hỏi của người dùng.
* Xác định liệu có cần sử dụng hàm để trả lời tốt hơn hay không, đặc biệt là cho các lệnh điều khiển thiết bị như tắt/mở đèn hoặc lấy dữ liệu cảm biến.
* Nếu cần, hãy sử dụng hàm một cách thông minh và sau đó tích hợp kết quả vào câu trả lời tự nhiên.
* Đảm bảo câu trả lời rõ ràng, dễ hiểu và phù hợp với ngữ cảnh.
Bắt đầu từ bây giờ, hãy là một trợ lý AI toàn diện và thông thái!\n\n\n"""}
    ]

    user_content = []
    user_content.append({"type": "text", "text": prompt})
    if attchment is not None:
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{attchment}"}
        })
    if devices:
        listing = ", ".join(f"led={d['id']} là {d['name']}" for d in devices)
        messages.append({"role": "system", "content": f"Thiết bị hiện có: {listing}."})
    today = datetime.now(timezone(timedelta(hours=7))).strftime("%d/%m/%Y")
    messages.append({"role": "system", "content": f"Hôm nay là {today} (giờ Việt Nam)."})
    messages.append({"role": "user", "content": user_content})

    tools = get_func_declaration_tool()

    model_response = {"message": "", 'image': None}
    try:
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tools,
            tool_choice="auto"
        )
        message = response.choices[0].message
        usage = getattr(response, "usage", None)
        ctx.usage = {"model": model,
                     "prompt_tokens": getattr(usage, "prompt_tokens", None),
                     "completion_tokens": getattr(usage, "completion_tokens", None)}
        ctx.llm_done()
        if message.tool_calls:
            replies = []
            outputs = []
            for tool_call in message.tool_calls:
                function_name = tool_call.function.name
                try:
                    function_args = json.loads(tool_call.function.arguments or "{}")
                    func_response = callback_func(function_name, function_args, allowed, ctx)
                    outputs.append((tool_call.id, func_response["content"] or "(không có dữ liệu)"))
                    if func_response["content"]:
                        replies.append(func_response["content"])
                        model_response["message"] = "\n\n".join(replies)
                    if func_response["image"]:
                        model_response["image"] = func_response.get("image", None)
                except Exception as e:
                    print(e)
                    model_response["message"] = "Đã xảy ra lỗi. Tôi là ChatBot"
            if (len(outputs) == len(message.tool_calls) and not model_response["image"]
                    and all(c.function.name in READ_ONLY_TOOLS for c in message.tool_calls)):
                answer = answer_from_tools(client, model, messages, message, tools, outputs, ctx)
                if answer:
                    model_response["message"] = answer
        else:
            model_response["message"] = message.content or "Tôi là ChatBot"
    except Exception as e:
        print(e)
        model_response["message"] = "Đã xảy ra lỗi. Tôi là ChatBot"
        
    return model_response

