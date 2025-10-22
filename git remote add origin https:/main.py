import logging
import random
import json
import asyncio
import re
from typing import Dict, List, Tuple
from datetime import datetime, timedelta
import sqlite3
import os
import shutil
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, MessageHandler, filters

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.FileHandler('bot.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Конфигурация бота
BOT_TOKEN = "8455502884:AAHNPG2Ou_QlX0M4GZq3uZcpODd6zIkraZo
"
ADMIN_IDS = [8378217976]  # Замените на ID администраторов

# База данных
DB_NAME = "raffle_bot.db"
BACKUP_DIR = "backups"

# Призы по умолчанию
DEFAULT_PRIZES = [
    {"id": 1, "name": "🏆 ГЛАВНЫЙ ПРИЗ 1", "probability": 0.0005, "active": True},
    {"id": 2, "name": "🏆 ГЛАВНЫЙ ПРИЗ 2", "probability": 0.0005, "active": True},
    {"id": 3, "name": "💰 Крупный приз", "probability": 0.05, "active": True},
    {"id": 4, "name": "🎁 Средний приз", "probability": 0.15, "active": True},
    {"id": 5, "name": "📦 Малый приз", "probability": 0.30, "active": True},
    {"id": 6, "name": "✨ Утешительный приз", "probability": 0.494, "active": True}
]

class RaffleBot:
    def __init__(self):
        self.init_database()
        self.create_backup_dir()
    
    def init_database(self):
        """Инициализация базы данных"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Таблица пользователей
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                phone TEXT UNIQUE,
                first_name TEXT,
                last_name TEXT,
                phone_verified BOOLEAN DEFAULT FALSE,
                verification_code TEXT,
                registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица розыгрышей
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS raffle_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                prize TEXT,
                win_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (user_id)
            )
        ''')
        
        # Таблица последних участий
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS last_participations (
                user_id INTEGER PRIMARY KEY,
                last_participation TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (user_id)
            )
        ''')
        
        # Таблица призов
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS prizes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                probability REAL,
                active BOOLEAN DEFAULT TRUE
            )
        ''')
        
        # Таблица логов
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS action_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action TEXT,
                details TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Инициализация призов
        cursor.execute('SELECT COUNT(*) FROM prizes')
        if cursor.fetchone()[0] == 0:
            for prize in DEFAULT_PRIZES:
                cursor.execute(
                    'INSERT INTO prizes (name, probability, active) VALUES (?, ?, ?)',
                    (prize['name'], prize['probability'], prize['active'])
                )
        
        conn.commit()
        conn.close()
        
        self.log_action(None, "SYSTEM", "Database initialized")
    
    def create_backup_dir(self):
        """Создание директории для бэкапов"""
        if not os.path.exists(BACKUP_DIR):
            os.makedirs(BACKUP_DIR)
    
    def backup_database(self):
        """Создание резервной копии базы данных"""
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_file = os.path.join(BACKUP_DIR, f"backup_{timestamp}.db")
            shutil.copy2(DB_NAME, backup_file)
            
            # Удаляем старые бэкапы (оставляем последние 10)
            backups = sorted([f for f in os.listdir(BACKUP_DIR) if f.startswith('backup_')])
            if len(backups) > 10:
                for old_backup in backups[:-10]:
                    os.remove(os.path.join(BACKUP_DIR, old_backup))
            
            self.log_action(None, "SYSTEM", f"Database backup created: {backup_file}")
            return True
        except Exception as e:
            self.log_action(None, "SYSTEM", f"Backup failed: {str(e)}")
            return False
    
    def log_action(self, user_id: int, action: str, details: str = ""):
        """Логирование действий"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute(
            'INSERT INTO action_logs (user_id, action, details) VALUES (?, ?, ?)',
            (user_id, action, details)
        )
        
        conn.commit()
        conn.close()
        
        logger.info(f"User {user_id}: {action} - {details}")
    
    def get_user_profile(self, user_id: int) -> Dict:
        """Получение профиля пользователя"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT phone, first_name, last_name, phone_verified FROM users WHERE user_id = ?
        ''', (user_id,))
        
        result = cursor.fetchone()
        conn.close()
        
        if result:
            return {
                "phone": result[0],
                "first_name": result[1],
                "last_name": result[2],
                "phone_verified": bool(result[3])
            }
        return None
    
    def save_user_profile(self, user_id: int, phone: str, first_name: str, last_name: str):
        """Сохранение профиля пользователя"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Генерация кода верификации
        verification_code = ''.join([str(random.randint(0, 9)) for _ in range(6)])
        
        cursor.execute('''
            INSERT OR REPLACE INTO users (user_id, phone, first_name, last_name, phone_verified, verification_code)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, phone, first_name, last_name, False, verification_code))
        
        conn.commit()
        conn.close()
        
        self.log_action(user_id, "PROFILE_SAVED", f"Phone: {phone}")
        return verification_code
    
    def verify_phone(self, user_id: int, code: str) -> bool:
        """Верификация номера телефона"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT verification_code FROM users WHERE user_id = ?
        ''', (user_id,))
        
        result = cursor.fetchone()
        if result and result[0] == code:
            cursor.execute('''
                UPDATE users SET phone_verified = TRUE, verification_code = NULL WHERE user_id = ?
            ''', (user_id,))
            conn.commit()
            conn.close()
            
            self.log_action(user_id, "PHONE_VERIFIED")
            return True
        
        conn.close()
        self.log_action(user_id, "PHONE_VERIFICATION_FAILED", f"Code: {code}")
        return False
    
    def can_participate(self, user_id: int) -> Tuple[bool, str]:
        """Проверка возможности участия в розыгрыше"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Проверка верификации телефона
        cursor.execute('SELECT phone_verified FROM users WHERE user_id = ?', (user_id,))
        user_result = cursor.fetchone()
        
        if not user_result or not user_result[0]:
            conn.close()
            return False, "❌ Телефон не верифицирован"
        
        # Проверка последнего участия
        cursor.execute('SELECT last_participation FROM last_participations WHERE user_id = ?', (user_id,))
        result = cursor.fetchone()
        
        if result:
            last_participation = datetime.fromisoformat(result[0])
            now = datetime.now()
            if now - last_participation < timedelta(hours=24):
                next_participation = last_participation + timedelta(hours=24)
                time_left = next_participation - now
                hours_left = int(time_left.total_seconds() // 3600)
                minutes_left = int((time_left.total_seconds() % 3600) // 60)
                
                conn.close()
                return False, f"⏳ Следующее участие через {hours_left}ч {minutes_left}м"
        
        conn.close()
        return True, "✅ Можно участвовать"
    
    def update_participation_time(self, user_id: int):
        """Обновление времени последнего участия"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO last_participations (user_id, last_participation)
            VALUES (?, CURRENT_TIMESTAMP)
        ''', (user_id,))
        
        conn.commit()
        conn.close()
    
    def get_prizes(self) -> List[Dict]:
        """Получение списка призов"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('SELECT id, name, probability, active FROM prizes ORDER BY probability ASC')
        prizes = []
        for row in cursor.fetchall():
            prizes.append({
                "id": row[0],
                "name": row[1],
                "probability": row[2],
                "active": bool(row[3])
            })
        
        conn.close()
        return prizes
    
    def update_prize(self, prize_id: int, name: str, probability: float, active: bool):
        """Обновление приза"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            UPDATE prizes SET name = ?, probability = ?, active = ? WHERE id = ?
        ''', (name, probability, active, prize_id))
        
        conn.commit()
        conn.close()
    
    def add_prize(self, name: str, probability: float) -> bool:
        """Добавление нового приза"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Проверяем общую вероятность
        cursor.execute('SELECT SUM(probability) FROM prizes WHERE active = TRUE')
        total_probability = cursor.fetchone()[0] or 0
        
        if total_probability + probability > 1.0:
            conn.close()
            return False
        
        cursor.execute('''
            INSERT INTO prizes (name, probability, active) VALUES (?, ?, ?)
        ''', (name, probability, True))
        
        conn.commit()
        conn.close()
        return True
    
    def delete_prize(self, prize_id: int):
        """Удаление приза"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('DELETE FROM prizes WHERE id = ?', (prize_id,))
        
        conn.commit()
        conn.close()
    
    def weighted_random_choice(self) -> str:
        """Взвешенный случайный выбор приза"""
        prizes = self.get_prizes()
        active_prizes = [p for p in prizes if p['active']]
        
        if not active_prizes:
            return "❌ Призы не настроены"
        
        random_value = random.random()
        cumulative_probability = 0.0
        
        for prize in active_prizes:
            cumulative_probability += prize["probability"]
            if random_value <= cumulative_probability:
                return prize["name"]
        
        return active_prizes[-1]["name"]
    
    def save_raffle_result(self, user_id: int, prize: str):
        """Сохранение результата розыгрыша"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO raffle_results (user_id, prize)
            VALUES (?, ?)
        ''', (user_id, prize))
        
        conn.commit()
        conn.close()
        
        self.log_action(user_id, "RAFFLE_PARTICIPATION", f"Prize: {prize}")
    
    def get_raffle_history(self, user_id: int) -> List:
        """Получение истории розыгрышей пользователя"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT prize, win_date FROM raffle_results 
            WHERE user_id = ? 
            ORDER BY win_date DESC
            LIMIT 10
        ''', (user_id,))
        
        results = cursor.fetchall()
        conn.close()
        
        return [{"prize": row[0], "date": row[1]} for row in results]
    
    def get_statistics(self) -> Dict:
        """Получение общей статистики"""
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('SELECT COUNT(*) FROM users')
        total_users = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM users WHERE phone_verified = TRUE')
        verified_users = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM raffle_results')
        total_participations = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(DISTINCT user_id) FROM raffle_results')
        unique_participants = cursor.fetchone()[0]
        
        cursor.execute('''
            SELECT prize, COUNT(*) as count 
            FROM raffle_results 
            GROUP BY prize 
            ORDER BY count DESC
        ''')
        prize_stats = {row[0]: row[1] for row in cursor.fetchall()}
        
        conn.close()
        
        return {
            "total_users": total_users,
            "verified_users": verified_users,
            "total_participations": total_participations,
            "unique_participants": unique_participants,
            "prize_stats": prize_stats
        }

# Инициализация бота
raffle_bot = RaffleBot()

def is_admin(user_id: int) -> bool:
    """Проверка является ли пользователь администратором"""
    return user_id in ADMIN_IDS

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    user = update.effective_user
    
    keyboard = [
        [InlineKeyboardButton("👤 Личный кабинет", callback_data="profile")],
        [InlineKeyboardButton("🎰 Участвовать в розыгрыше", callback_data="raffle")],
        [InlineKeyboardButton("📊 Статистика", callback_data="stats")]
    ]
    
    # Добавляем админ-панель для администраторов
    if is_admin(user.id):
        keyboard.append([InlineKeyboardButton("⚙️ Админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        f"Привет, {user.first_name}! 👋\n\n"
        "Добро пожаловать в бот розыгрышей!\n\n"
        "Выберите действие:",
        reply_markup=reply_markup
    )
    
    raffle_bot.log_action(user.id, "START_COMMAND")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик нажатий на кнопки"""
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    
    if query.data == "profile":
        await show_profile(query, user_id)
    elif query.data == "raffle":
        await start_raffle(query, user_id)
    elif query.data == "stats":
        await show_stats(query, user_id)
    elif query.data == "edit_profile":
        await edit_profile(query)
    elif query.data == "verify_phone":
        await request_verification_code(query, user_id)
    elif query.data == "back_to_main":
        await back_to_main_menu(query, user_id)
    elif query.data == "admin_panel":
        await admin_panel(query, user_id)
    elif query.data.startswith("admin_"):
        await admin_button_handler(query, user_id)

async def show_profile(query, user_id):
    """Показать личный кабинет"""
    profile = raffle_bot.get_user_profile(user_id)
    
    if not profile:
        keyboard = [
            [InlineKeyboardButton("✏️ Заполнить профиль", callback_data="edit_profile")],
            [InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.edit_message_text(
            "📝 Ваш профиль еще не заполнен.\n\n"
            "Для участия в розыгрыше необходимо заполнить профиль и верифицировать телефон.",
            reply_markup=reply_markup
        )
    else:
        verification_status = "✅ Верифицирован" if profile['phone_verified'] else "❌ Не верифицирован"
        
        keyboard = [
            [InlineKeyboardButton("✏️ Редактировать профиль", callback_data="edit_profile")]
        ]
        
        if not profile['phone_verified']:
            keyboard.append([InlineKeyboardButton("📱 Верифицировать телефон", callback_data="verify_phone")])
        
        keyboard.append([InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")])
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        profile_text = (
            "👤 Ваш профиль:\n\n"
            f"📱 Телефон: {profile['phone']}\n"
            f"🔒 Статус: {verification_status}\n"
            f"👤 Имя: {profile['first_name']}\n"
            f"👥 Фамилия: {profile['last_name']}"
        )
        
        await query.edit_message_text(profile_text, reply_markup=reply_markup)

async def edit_profile(query):
    """Редактирование профиля"""
    await query.edit_message_text(
        "📝 Для заполнения профиля отправьте сообщение в формате:\n\n"
        "Телефон Имя Фамилия\n\n"
        "Например:\n"
        "+79123456789 Иван Иванов\n\n"
        "📞 Телефон должен быть в международном формате"
    )

async def request_verification_code(query, user_id):
    """Запрос кода верификации"""
    profile = raffle_bot.get_user_profile(user_id)
    if profile and not profile['phone_verified']:
        # В реальном приложении здесь должен быть код для отправки SMS
        # Для демонстрации мы просто покажем код в сообщении
        
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute('SELECT verification_code FROM users WHERE user_id = ?', (user_id,))
        code = cursor.fetchone()[0]
        conn.close()
        
        await query.edit_message_text(
            f"📱 Код верификации для {profile['phone']}:\n\n"
            f"🔢 **{code}**\n\n"
            "Отправьте этот код в ответном сообщении для верификации телефона.\n\n"
            "⚠️ В реальном приложении этот код был бы отправлен по SMS."
        )
    else:
        await query.edit_message_text("❌ Телефон уже верифицирован или профиль не заполнен")

async def start_raffle(query, user_id):
    """Запуск розыгрыша"""
    can_participate, message = raffle_bot.can_participate(user_id)
    
    if not can_participate:
        keyboard = [
            [InlineKeyboardButton("👤 Личный кабинет", callback_data="profile")],
            [InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.edit_message_text(message, reply_markup=reply_markup)
        return
    
    # Запускаем розыгрыш
    prize = raffle_bot.weighted_random_choice()
    
    # Сохраняем результат и обновляем время участия
    raffle_bot.save_raffle_result(user_id, prize)
    raffle_bot.update_participation_time(user_id)
    
    # Создаем анимацию розыгрыша
    message_obj = await query.edit_message_text("🎰 Крутим барабан...")
    
    # Имитация анимации
    for i in range(3):
        symbols = ["🎰", "🎲", "🎯", "🎮"]
        await query.edit_message_text(f"🎰 Крутим барабан{'.' * (i + 1)} {random.choice(symbols)}")
        await asyncio.sleep(0.5)
    
    # Показываем результат
    if "ГЛАВНЫЙ ПРИЗ" in prize:
        congratulation = "🎉 ПОЗДРАВЛЯЕМ! ВЫ ВЫИГРАЛИ ГЛАВНЫЙ ПРИЗ! 🎉"
    else:
        congratulation = "🎊 Поздравляем с выигрышем!"
    
    # Получаем вероятность выигрыша
    prizes = raffle_bot.get_prizes()
    prize_prob = next((p['probability'] * 100 for p in prizes if p['name'] == prize), 0)
    
    keyboard = [
        [InlineKeyboardButton("👤 Личный кабинет", callback_data="profile")],
        [InlineKeyboardButton("📊 Статистика", callback_data="stats")],
        [InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        f"{congratulation}\n\n"
        f"🏆 Ваш приз: {prize}\n\n"
        f"🎯 Шанс на выигрыш: {prize_prob:.2f}%\n\n"
        f"⏰ Следующее участие будет доступно через 24 часа",
        reply_markup=reply_markup
    )

async def show_stats(query, user_id):
    """Показать статистику"""
    history = raffle_bot.get_raffle_history(user_id)
    profile = raffle_bot.get_user_profile(user_id)
    
    if not history:
        stats_text = "📊 У вас еще нет участий в розыгрышах."
    else:
        stats_text = "📊 Ваша статистика:\n\n"
        stats_text += "🎯 Последние розыгрыши:\n"
        for i, result in enumerate(history, 1):
            stats_text += f"{i}. {result['prize']} - {result['date'][:10]}\n"
    
    # Добавляем информацию о следующем участии
    can_participate, message = raffle_bot.can_participate(user_id)
    if can_participate:
        stats_text += f"\n✅ {message}"
    else:
        stats_text += f"\n❌ {message}"
    
    keyboard = [
        [InlineKeyboardButton("🎰 Участвовать в розыгрыше", callback_data="raffle")],
        [InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(stats_text, reply_markup=reply_markup)

async def back_to_main_menu(query, user_id):
    """Вернуться в главное меню"""
    user = query.from_user
    keyboard = [
        [InlineKeyboardButton("👤 Личный кабинет", callback_data="profile")],
        [InlineKeyboardButton("🎰 Участвовать в розыгрыше", callback_data="raffle")],
        [InlineKeyboardButton("📊 Статистика", callback_data="stats")]
    ]
    
    if is_admin(user_id):
        keyboard.append([InlineKeyboardButton("⚙️ Админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        f"Главное меню\n\n"
        f"Привет, {user.first_name}! Выберите действие:",
        reply_markup=reply_markup
    )

# Админ-функции
async def admin_panel(query, user_id):
    """Панель администратора"""
    if not is_admin(user_id):
        await query.edit_message_text("❌ Доступ запрещен")
        return
    
    keyboard = [
        [InlineKeyboardButton("📊 Общая статистика", callback_data="admin_stats")],
        [InlineKeyboardButton("🎁 Управление призами", callback_data="admin_prizes")],
        [InlineKeyboardButton("💾 Создать бэкап", callback_data="admin_backup")],
        [InlineKeyboardButton("📋 Логи действий", callback_data="admin_logs")],
        [InlineKeyboardButton("🔙 Назад", callback_data="back_to_main")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        "⚙️ Панель администратора\n\n"
        "Выберите раздел для управления:",
        reply_markup=reply_markup
    )

async def admin_button_handler(query, user_id):
    """Обработчик кнопок админ-панели"""
    if not is_admin(user_id):
        await query.edit_message_text("❌ Доступ запрещен")
        return
    
    if query.data == "admin_stats":
        await admin_show_stats(query)
    elif query.data == "admin_prizes":
        await admin_manage_prizes(query)
    elif query.data == "admin_backup":
        await admin_create_backup(query)
    elif query.data == "admin_logs":
        await admin_show_logs(query)
    elif query.data == "admin_add_prize":
        await admin_add_prize(query)
    elif query.data.startswith("admin_edit_prize_"):
        prize_id = int(query.data.split("_")[-1])
        await admin_edit_prize(query, prize_id)
    elif query.data.startswith("admin_delete_prize_"):
        prize_id = int(query.data.split("_")[-1])
        await admin_delete_prize(query, prize_id)
    elif query.data.startswith("admin_toggle_prize_"):
        prize_id = int(query.data.split("_")[-1])
        await admin_toggle_prize(query, prize_id)

async def admin_show_stats(query):
    """Показать общую статистику"""
    stats = raffle_bot.get_statistics()
    
    stats_text = (
        "📊 Общая статистика:\n\n"
        f"👥 Всего пользователей: {stats['total_users']}\n"
        f"✅ Верифицированных: {stats['verified_users']}\n"
        f"🎰 Всего участий: {stats['total_participations']}\n"
        f"🎯 Уникальных участников: {stats['unique_participants']}\n\n"
        "🏆 Статистика по призам:\n"
    )
    
    for prize, count in stats['prize_stats'].items():
        stats_text += f"• {prize}: {count} раз\n"
    
    keyboard = [
        [InlineKeyboardButton("🔙 В админ-панель", callback_data="admin_panel")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(stats_text, reply_markup=reply_markup)

async def admin_manage_prizes(query):
    """Управление призами"""
    prizes = raffle_bot.get_prizes()
    
    prizes_text = "🎁 Управление призами:\n\n"
    total_probability = 0
    
    keyboard = []
    for prize in prizes:
        status = "✅" if prize['active'] else "❌"
        prizes_text += f"{status} {prize['name']}\n"
        prizes_text += f"   Вероятность: {prize['probability'] * 100:.2f}%\n\n"
        total_probability += prize['probability'] if prize['active'] else 0
        
        keyboard.append([
            InlineKeyboardButton(f"✏️ {prize['id']}", callback_data=f"admin_edit_prize_{prize['id']}"),
            InlineKeyboardButton(f"{'❌' if prize['active'] else '✅'} {prize['id']}", 
                               callback_data=f"admin_toggle_prize_{prize['id']}"),
            InlineKeyboardButton(f"🗑️ {prize['id']}", callback_data=f"admin_delete_prize_{prize['id']}")
        ])
    
    prizes_text += f"📊 Общая вероятность: {total_probability * 100:.2f}%"
    
    keyboard.append([InlineKeyboardButton("➕ Добавить приз", callback_data="admin_add_prize")])
    keyboard.append([InlineKeyboardButton("🔙 В админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(prizes_text, reply_markup=reply_markup)

async def admin_add_prize(query):
    """Добавление нового приза"""
    await query.edit_message_text(
        "➕ Добавление нового приза\n\n"
        "Отправьте данные в формате:\n"
        "Название_приза;Вероятность\n\n"
        "Например:\n"
        "🎯 Новый приз;0.1\n\n"
        "Вероятность должна быть в диапазоне 0-1"
    )

async def admin_edit_prize(query, prize_id):
    """Редактирование приза"""
    prizes = raffle_bot.get_prizes()
    prize = next((p for p in prizes if p['id'] == prize_id), None)
    
    if prize:
        await query.edit_message_text(
            f"✏️ Редактирование приза:\n\n"
            f"Текущее название: {prize['name']}\n"
            f"Текущая вероятность: {prize['probability'] * 100:.2f}%\n\n"
            f"Отправьте новые данные в формате:\n"
            f"Новое_название;Новая_вероятность\n\n"
            f"Например:\n"
            f"🎯 Обновленный приз;0.15"
        )
    else:
        await query.edit_message_text("❌ Приз не найден")

async def admin_delete_prize(query, prize_id):
    """Удаление приза"""
    raffle_bot.delete_prize(prize_id)
    raffle_bot.log_action(query.from_user.id, "PRIZE_DELETED", f"Prize ID: {prize_id}")
    
    keyboard = [
        [InlineKeyboardButton("🔙 К управлению призами", callback_data="admin_prizes")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text("✅ Приз удален", reply_markup=reply_markup)

async def admin_toggle_prize(query, prize_id):
    """Включение/выключение приза"""
    prizes = raffle_bot.get_prizes()
    prize = next((p for p in prizes if p['id'] == prize_id), None)
    
    if prize:
        raffle_bot.update_prize(prize_id, prize['name'], prize['probability'], not prize['active'])
        action = "активирован" if not prize['active'] else "деактивирован"
        raffle_bot.log_action(query.from_user.id, "PRIZE_TOGGLED", f"Prize ID: {prize_id}, Action: {action}")
        
        keyboard = [
            [InlineKeyboardButton("🔙 К управлению призами", callback_data="admin_prizes")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await query.edit_message_text(f"✅ Приз {action}", reply_markup=reply_markup)

async def admin_create_backup(query):
    """Создание резервной копии"""
    success = raffle_bot.backup_database()
    
    if success:
        message = "✅ Резервная копия создана успешно"
    else:
        message = "❌ Ошибка при создании резервной копии"
    
    keyboard = [
        [InlineKeyboardButton("🔙 В админ-панель", callback_data="admin_panel")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(message, reply_markup=reply_markup)

async def admin_show_logs(query):
    """Показать логи действий"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT user_id, action, details, timestamp 
        FROM action_logs 
        ORDER BY timestamp DESC 
        LIMIT 20
    ''')
    
    logs = cursor.fetchall()
    conn.close()
    
    if not logs:
        logs_text = "📋 Логи действий пусты"
    else:
        logs_text = "📋 Последние 20 действий:\n\n"
        for log in logs:
            user_id, action, details, timestamp = log
            logs_text += f"🕒 {timestamp[:19]}\n"
            logs_text += f"👤 User: {user_id}\n"
            logs_text += f"📝 Action: {action}\n"
            if details:
                logs_text += f"📋 Details: {details}\n"
            logs_text += "─" * 20 + "\n"
    
    keyboard = [
        [InlineKeyboardButton("🔙 В админ-панель", callback_data="admin_panel")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(logs_text, reply_markup=reply_markup)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик текстовых сообщений"""
    user_id = update.effective_user.id
    text = update.message.text
    
    # Проверяем, является ли сообщение данными для профиля
    if re.match(r'^\+?[0-9\s\-\(\)]+ [а-яА-Яa-zA-Z]+ [а-яА-Яa-zA-Z]+$', text):
        parts = text.split()
        if len(parts) >= 3:
            phone = parts[0]
            first_name = parts[1]
            last_name = ' '.join(parts[2:])
            
            # Валидация номера телефона
            if not re.match(r'^\+?[0-9\s\-\(\)]{10,}$', phone):
                await update.message.reply_text(
                    "❌ Неверный формат телефона. Используйте международный формат:\n\n"
                    "Например: +79123456789"
                )
                return
            
            # Сохраняем профиль
            verification_code = raffle_bot.save_user_profile(user_id, phone, first_name, last_name)
            
            keyboard = [
                [InlineKeyboardButton("📱 Верифицировать телефон", callback_data="verify_phone")],
                [InlineKeyboardButton("👤 Посмотреть профиль", callback_data="profile")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await update.message.reply_text(
                "✅ Профиль успешно сохранен!\n\n"
                f"📱 Телефон: {phone}\n"
                f"👤 Имя: {first_name}\n"
                f"👥 Фамилия: {last_name}\n\n"
                "Для участия в розыгрыше необходимо верифицировать телефон.",
                reply_markup=reply_markup
            )
        else:
            await update.message.reply_text(
                "❌ Неверный формат. Пожалуйста, отправьте данные в формате:\n\n"
                "Телефон Имя Фамилия\n\n"
                "Например:\n"
                "+79123456789 Иван Иванов"
            )
    
    # Проверяем, является ли сообщение кодом верификации
    elif re.match(r'^\d{6}$', text):
        if raffle_bot.verify_phone(user_id, text):
            keyboard = [
                [InlineKeyboardButton("🎰 Участвовать в розыгрыше", callback_data="raffle")],
                [InlineKeyboardButton("👤 Личный кабинет", callback_data="profile")]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await update.message.reply_text(
                "✅ Телефон успешно верифицирован!\n\n"
                "Теперь вы можете участвовать в розыгрыше.\n"
                "Участвовать можно один раз в 24 часа.",
                reply_markup=reply_markup
            )
        else:
            await update.message.reply_text("❌ Неверный код верификации. Попробуйте еще раз.")
    
    # Обработка команд админ-панели
    elif is_admin(user_id) and ';' in text:
        try:
            parts = text.split(';')
            if len(parts) == 2:
                name = parts[0].strip()
                probability = float(parts[1].strip())
                
                if raffle_bot.add_prize(name, probability):
                    await update.message.reply_text(f"✅ Приз '{name}' добавлен с вероятностью {probability * 100:.2f}%")
                    raffle_bot.log_action(user_id, "PRIZE_ADDED", f"Name: {name}, Probability: {probability}")
                else:
                    await update.message.reply_text("❌ Не удалось добавить приз. Проверьте общую вероятность.")
            
            elif len(parts) == 3:
                prize_id = int(parts[0].strip())
                name = parts[1].strip()
                probability = float(parts[2].strip())
                
                raffle_bot.update_prize(prize_id, name, probability, True)
                await update.message.reply_text(f"✅ Приз обновлен: '{name}' с вероятностью {probability * 100:.2f}%")
                raffle_bot.log_action(user_id, "PRIZE_UPDATED", f"ID: {prize_id}, Name: {name}, Probability: {probability}")
        
        except ValueError:
            await update.message.reply_text("❌ Ошибка в формате данных")
    
    else:
        await update.message.reply_text(
            "❌ Не понимаю ваше сообщение.\n\n"
            "Доступные команды:\n"
            "• Заполнение профиля: Телефон Имя Фамилия\n"
            "• Верификация: 6-значный код\n"
            "• Используйте кнопки для навигации"
        )

def main():
    """Запуск бота"""
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Запуск бота
    print("Бот запущен...")
    application.run_polling()

if __name__ == "__main__":
    main()
