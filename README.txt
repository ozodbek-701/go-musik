TINGLA / TARONA USLUBIDAGI TELEGRAM BOT (ADMIN PANEL BILAN)

1. Kutubxonalarni o'rnatish:
   pip install -r requirements.txt

2. Tizimda ffmpeg o'rnatilgan bo'lishi kerak (MP3 va video birlashtirish uchun).

3. bot.py faylidagi BOT_TOKEN o'rniga @BotFather dan olingan tokenni yozing:
   BOT_TOKEN = os.getenv("BOT_TOKEN", "SIZNING_BOT_TOKENINGIZ")

   Admin ID allaqachon kiritilgan:
   ADMIN_IDS = {8425556930}

4. Ishga tushirish:
   python bot.py

5. Admin panel buyruqlari:
   Botga /admin yozing:
   - Statistika (foydalanuvchilar va yuklamalar soni)
   - Xabar yuborish (barcha foydalanuvchilarga reklama/e'lon tarqatish)
   - Majburiy obuna kanallarini qo'shish va o'chirish
