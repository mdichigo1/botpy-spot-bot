import asyncio
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
import ccxt
import pandas as pd
import time
from telegram.request import HTTPXRequest

BOT_TOKEN = "8348396756:AAHWvQ6vPA8fKu98Dnlf454nm5SgUHttAjI"

exchange = ccxt.binance()
symbol = 'BTC/USDT'

CHAT_ID = None
bot_running = False

# 💰 ACCOUNT
balance = 1000
trades = []
trade_history = []
total_profit = 0
wins = 0
losses = 0

# 🎯 LEVELS (RSI + SIZE)
LEVELS = [
    {"buy": 45, "sell": 55, "size": 100},
    {"buy": 35, "sell": 60, "size": 50},
    {"buy": 25, "sell": 70, "size": 25}
]

triggered_levels = set()

STOP_LOSS = 0.99
TAKE_PROFIT = 1.02

# ⚡ CACHE
last_price = None
last_rsi = None
last_ema = None
last_message_time = 0

# 📊 RSI
def calculate_rsi(data, period=14):
    delta = data['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

# 🔒 SAFE SEND (ANTI TIMEOUT)
async def safe_send(context, text):
    global last_message_time

    if time.time() - last_message_time < 1:
        return

    for _ in range(3):
        try:
            await context.bot.send_message(chat_id=CHAT_ID, text=text)
            last_message_time = time.time()
            return
        except:
            await asyncio.sleep(1)

# 🤖 AUTO LOOP
async def auto_signal(context: ContextTypes.DEFAULT_TYPE):
    global last_price, last_rsi, last_ema
    global balance, trades, total_profit, wins, losses

    if not bot_running or CHAT_ID is None:
        return

    try:
        ohlcv = await asyncio.to_thread(exchange.fetch_ohlcv, symbol, '1m', limit=100)

        df = pd.DataFrame(ohlcv, columns=['time','open','high','low','close','volume'])
        df['rsi'] = calculate_rsi(df)
        df['ema'] = df['close'].ewm(span=50).mean()

        rsi = df['rsi'].iloc[-1]
        price = df['close'].iloc[-1]
        ema = df['ema'].iloc[-1]

        prev = last_price

        last_price = price
        last_rsi = rsi
        last_ema = ema

        print(f"RSI: {rsi}, Price: {price}")

        # 🟢 BUY
        for lvl in LEVELS:
            if (
                rsi < lvl["buy"]
                and lvl["buy"] not in triggered_levels
                and prev is not None
                and price > prev
                and price > ema * 0.995
            ):
                amount = lvl["size"] / price

                trades.append({
                    "entry": price,
                    "amount": amount,
                    "size": lvl["size"],
                    "buy": lvl["buy"],
                    "sell": lvl["sell"]
                })

                triggered_levels.add(lvl["buy"])

                await safe_send(
                    context,
                    f"🟢 BUY ${lvl['size']} | RSI<{lvl['buy']} @ {price}"
                )

        # 🔄 RESET
        for lvl in LEVELS:
            if rsi > lvl["buy"] + 2:
                triggered_levels.discard(lvl["buy"])

        # 🔴 SELL / MANAGE
        new_trades = []

        for t in trades:
            entry = t["entry"]
            sell = t["sell"]
            pnl = (price - entry) * t["amount"]

            if price <= entry * STOP_LOSS:
                balance += pnl
                total_profit += pnl
                losses += 1
                trade_history.append({"entry": entry, "exit": price, "profit": pnl})
                await safe_send(context, f"❌ SL | {round(pnl,2)}")

            elif price >= entry * TAKE_PROFIT:
                balance += pnl
                total_profit += pnl
                wins += 1
                trade_history.append({"entry": entry, "exit": price, "profit": pnl})
                await safe_send(context, f"✅ TP | {round(pnl,2)}")

            elif rsi > sell:
                balance += pnl
                total_profit += pnl
                if pnl > 0:
                    wins += 1
                else:
                    losses += 1

                trade_history.append({"entry": entry, "exit": price, "profit": pnl})
                await safe_send(context, f"🔴 EXIT RSI>{sell} | {round(pnl,2)}")

            else:
                new_trades.append(t)

        trades[:] = new_trades

    except Exception as e:
        print("Error:", e)

# 📲 COMMANDS

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global CHAT_ID
    CHAT_ID = update.effective_chat.id
    await update.message.reply_text("⚡ Bot Ready")

async def autoon(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global bot_running
    bot_running = True
    await update.message.reply_text("✅ Auto ON")

async def autooff(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global bot_running
    bot_running = False
    await update.message.reply_text("🛑 Auto OFF")

async def trades_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not trades:
        await update.message.reply_text("No trades")
        return

    msg = f"📊 Trades (Price: {round(last_price,2)})\n"
    total = 0

    for i, t in enumerate(trades, 1):
        pnl = (last_price - t["entry"]) * t["amount"]
        total += pnl
        msg += f"\n#{i} | ${t['size']} | {round(pnl,2)}"

    msg += f"\n\n💰 Total PnL: {round(total,2)}"
    await update.message.reply_text(msg)

async def history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not trade_history:
        await update.message.reply_text("No trades yet")
        return

    msg = "📜 Trade History:\n"
    for t in trade_history[-10:]:
        msg += f"\nEntry: {round(t['entry'],2)} → Exit: {round(t['exit'],2)} | {round(t['profit'],2)}"

    await update.message.reply_text(msg)

async def wallet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"💰 Balance: {round(balance,2)}\n"
        f"📈 Profit: {round(total_profit,2)}\n"
        f"🏆 Wins: {wins} | ❌ Losses: {losses}"
    )

async def levels_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = "📊 Levels:\n\n"
    for lvl in LEVELS:
        msg += f"BUY<{lvl['buy']} → SELL>{lvl['sell']} | ${lvl['size']}\n"
    await update.message.reply_text(msg)

async def setlevels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global LEVELS
    try:
        args = list(map(float, context.args))
        LEVELS = []

        for i in range(0, len(args), 3):
            LEVELS.append({
                "buy": args[i],
                "sell": args[i+1],
                "size": args[i+2]
            })

        await update.message.reply_text("✅ Levels updated")

    except:
        await update.message.reply_text("Usage:\n/setlevels 45 55 100 35 60 50")

# 🚀 RUN

request = HTTPXRequest(connect_timeout=10, read_timeout=10)

app = ApplicationBuilder().token(BOT_TOKEN).request(request).build()

app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("autoon", autoon))
app.add_handler(CommandHandler("autooff", autooff))
app.add_handler(CommandHandler("trades", trades_cmd))
app.add_handler(CommandHandler("history", history))
app.add_handler(CommandHandler("wallet", wallet))
app.add_handler(CommandHandler("levels", levels_cmd))
app.add_handler(CommandHandler("setlevels", setlevels))

app.job_queue.run_repeating(auto_signal, interval=3, first=1)

print("⚡ BOT RUNNING sniperrr")
app.run_polling()
