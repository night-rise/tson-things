import os
import logging
import re
import time
import json
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import requests
import random

# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

load_dotenv()
TOKEN = os.getenv("VK_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", 1117702681))
CONFIRMATION_CODE = os.getenv("CONFIRMATION_CODE", "your_confirmation_code")  # Получить в настройках Callback API

# --- Flask приложение ---
app = Flask(__name__)
CORS(app)

# --- Хранилище заявок (для простоты в памяти, при перезагрузке теряется) ---
pending_posts = {}
last_pending_for_admin = {}

def generate_post_id():
    return int(time.time() * 1000)

# --- Функция отправки сообщения от имени бота (используем токен сообщества) ---
def send_vk_message(peer_id, message, keyboard=None):
    url = "https://api.vk.com/method/messages.send"
    params = {
        "peer_id": peer_id,
        "message": message,
        "random_id": random.randint(1, 2**31),
        "access_token": TOKEN,
        "v": "5.199"
    }
    if keyboard:
        params["keyboard"] = keyboard
    response = requests.post(url, params=params)
    return response.json()

# --- Клавиатура для модерации ---
def moderation_keyboard(post_id: int):
    return {
        "one_time": True,
        "buttons": [
            [
                {"action": {"type": "text", "label": f"✅ Допустить #{post_id}"}, "color": "positive"},
                {"action": {"type": "text", "label": f"❌ Отказать #{post_id}"}, "color": "negative"}
            ]
        ]
    }

# --- Отправка заявки админу ---
def send_to_moderation(post_data, admin_id):
    post_id = generate_post_id()
    pending_posts[post_id] = post_data
    last_pending_for_admin[admin_id] = post_id

    text = (f"📩 **Новая заявка на публикацию #{post_id}**\n\n"
            f"📝 {post_data.get('text', '')}\n"
            f"📞 Контакт: {post_data.get('contact', 'Не указан')}\n"
            f"🖼️ Медиа: {post_data.get('media', 'Нет')}\n"
            f"👤 Анонимно: {'Да' if post_data.get('anonymous', False) else 'Нет'}\n"
            f"👤 Пользователь: {post_data.get('user_id', 'неизвестно')}")

    keyboard = json.dumps(moderation_keyboard(post_id))
    send_vk_message(admin_id, text, keyboard)

# --- Обработка входящих сообщений от пользователей (callback) ---
@app.route('/callback', methods=['POST'])
def callback():
    data = request.get_json()
    logger.info(f"Получен callback: {data}")

    # Проверка на подтверждение сервера
    if data.get('type') == 'confirmation':
        return CONFIRMATION_CODE

    # Обработка входящего сообщения
    if data.get('type') == 'message_new':
        message = data['object']['message']
        peer_id = message['peer_id']
        text = message.get('text', '').strip()

        # Простейшая логика: если текст содержит команду /start, отправляем приветствие
        if text == '/start' or text == 'Начать':
            send_vk_message(peer_id, "👋 Привет! Я бот ЦОНа. Используйте мини-приложение для отправки заявок.")
            return 'ok'

        # Здесь можно добавить обработку других текстовых команд, но основная логика переехала в мини-приложение.
        # Для обратной совместимости можно оставить обработку кнопок модерации.
        # Проверяем, не является ли сообщение нажатием на кнопку модерации
        match_approve = re.match(r"✅ Допустить #(\d+)", text)
        match_reject = re.match(r"❌ Отказать #(\d+)", text)
        if match_approve:
            post_id = int(match_approve.group(1))
            if post_id in pending_posts:
                # Удаляем заявку и уведомляем админа
                post_data = pending_posts.pop(post_id)
                # Здесь можно уведомить пользователя, но для упрощения просто отправим админу подтверждение
                send_vk_message(peer_id, f"✅ Заявка #{post_id} принята. Опубликуйте пост вручную.")
                # Уведомляем автора
                user_id = post_data.get('user_id')
                if user_id:
                    send_vk_message(user_id, "✅ Ваш пост принят к публикации. Он появится в сообществе в ближайшее время.")
            else:
                send_vk_message(peer_id, "❌ Заявка уже обработана или не найдена.")
            return 'ok'

        if match_reject:
            post_id = int(match_reject.group(1))
            if post_id in pending_posts:
                post_data = pending_posts.pop(post_id)
                send_vk_message(peer_id, f"❌ Заявка #{post_id} отклонена.")
                user_id = post_data.get('user_id')
                if user_id:
                    send_vk_message(user_id, "К сожалению, ваш пост не прошёл модерацию.")
            else:
                send_vk_message(peer_id, "❌ Заявка уже обработана или не найдена.")
            return 'ok'

        # Если ничего не подошло, отправляем стандартное сообщение
        send_vk_message(peer_id, "Используйте мини-приложение для отправки заявок.")

    return 'ok'

# --- Эндпоинты для мини-приложения (загрузка файлов, приём заявок) ---
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    filename = f"{int(time.time())}_{file.filename}"
    filepath = os.path.join(UPLOAD_FOLDER, filename)
    file.save(filepath)
    url = f"https://{os.getenv('PYTHONANYWHERE_DOMAIN', 'localhost')}/uploads/{filename}"
    return jsonify({'url': url}), 200

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

@app.route('/api/question', methods=['POST'])
def handle_question():
    data = request.get_json()
    if not data:
        return jsonify({'error': 'No data'}), 400
    rubric = data.get('rubric', '').strip()
    text = data.get('text', '').strip()
    contact = data.get('contact', '').strip()
    anonymous = data.get('anonymous', False)
    media = data.get('media', '')
    user_id = data.get('user_id')

    if not rubric or not text:
        return jsonify({'error': 'Rubric and text are required'}), 400

    post_data = {
        'user_id': user_id,
        'rubric': rubric,
        'text': text,
        'contact': contact,
        'media': media,
        'anonymous': anonymous
    }
    # Отправляем админу
    send_to_moderation(post_data, ADMIN_ID)
    return jsonify({'status': 'ok'}), 200

@app.route('/api/advert', methods=['POST'])
def handle_advert():
    # аналогично вопросу
    data = request.get_json()
    if not data:
        return jsonify({'error': 'No data'}), 400
    # ... (код из предыдущего примера)
    return jsonify({'status': 'ok'}), 200

@app.route('/api/review', methods=['POST'])
def handle_review():
    # аналогично
    return jsonify({'status': 'ok'}), 200

# --- Запуск (только Flask) ---
if __name__ == "__main__":
    app.run(host='0.0.0.0', port=5000)