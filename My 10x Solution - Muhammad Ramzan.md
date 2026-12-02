# My 10x Solution — Muhammad Ramzan

**Project:** Kiryana Store Manager
**Repository:** https://github.com/RamzanPUCIT/kiryana-store-manager

## 1. What problem am I solving?

My family runs a small grocery shop, Shahbaz General & Grocery Store (شہباز کریانہ سٹور). Like most kiryana shops in Pakistan, it keeps its books on paper. Stock is checked by eye. Regular customers buy on *udhaar* (credit), and each one has a page in a notebook. At night someone adds up the day's bills by hand.

That causes three problems. Nobody knows something has run out until a customer asks for it. Working out what a customer owes means flipping back through weeks of notebook entries, which leads to arguments. And the day's total takes time at the end of a long day, often with mistakes.

**Who has this problem:** the shopkeeper and the family members who help at the counter. Millions of small shops across Pakistan work the same way.

**My 10x claim:** the end-of-day count and the udhaar look-up go from manual work to zero effort:
- The day's report (sales, cash vs udhaar, top items, restock list, who owes what) is built automatically at 22:00.
- A customer's balance is one request away instead of a notebook search.
- A spoken or written shopping list becomes a priced bill in seconds.

*I have not timed the paper process yet. Measuring "before" and "after" at the shop is my next step, so this stays a claim until then.*

**Non-goal:** this is not a full POS. No barcode scanning, no multiple branches, no payment gateway, no supplier orders.

## 2. How did I implement it?

It is a Python **FastAPI** backend with a **SQLite** database. Five features, each built on program concepts:

1. **Stock.** Products have an English or Roman-Urdu name, an Urdu name, aliases, a price in rupees, current stock and a minimum level.
2. **Sales with receipts.** A sale is a single database transaction: it checks stock for every line, writes the bill, reduces stock and, for credit sales, adds a khata entry. If any line has too little stock, the API answers **409** and nothing changes. The receipt PDF, in English and Urdu Nastaliq, is rendered in a **background task**, so the counter gets an answer immediately.
3. **Udhaar khata.** Every credit sale is a positive entry and every payment a negative one, so a customer's balance is always the sum of their entries. A payment larger than the balance is rejected.
4. **Nightly PDF report.** SQL aggregations produce the day's numbers. WeasyPrint turns them into an A4 PDF that shapes Urdu correctly. A **cron job** (APScheduler, 22:00 Asia/Karachi) builds it every night. The report is **cached** per day and only rebuilt when that day's data changes.
5. **AI order entry.** A shopping list in Roman Urdu, Urdu or English goes to an LLM, Groq through the OpenAI-compatible API. The model has one narrow job: return JSON `{name, qty}` pairs. I validate that JSON and retry once if it is invalid. Then my own code matches the names to the catalogue and adds the real prices, so the model can never invent a price. Every call's tokens, latency and cost go into a log.

The owner logs in with a bcrypt-hashed password and gets a **JWT**. Every shop route requires it.

### The 5+ program concepts

| Concept | Used for |
| --- | --- |
| API endpoints | All shop operations, with proper status codes (201, 204, 400, 401, 404, 409) and validation |
| Database | SQLite, so sales, stock and the khata survive restarts; the sale is one transaction |
| Authentication | Owner login, JWT guard on every shop route |
| Background / cron jobs | Receipt rendering in the background; nightly report cron |
| Reporting: PDF | Receipts and the daily report, in English and Urdu |
| Caching | The daily report PDF, invalidated by a data fingerprint |
| LLM integration | Shopping-list parsing with validated JSON and a cost log |

All 7 concepts from the first table are used, so there are no swaps.

### How to try it

`python seed.py`, then `uvicorn app.main:app`. The README has the 5-minute demo path. The 8 automated tests and the CI demo run show it working, including a real AI order.

*Built with AI assistance (Claude), as the capstone brief allows.*
