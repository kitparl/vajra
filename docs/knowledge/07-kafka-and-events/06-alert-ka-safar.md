---
title: Alert ka safar (Telegram tak)
topic: kafka-and-events
level: beginner
---

# Alert ka safar (Telegram tak)

## Chhota example
Ghar me smoke alarm laga hai:
- **Dhuan dikhte hi alarm bajta hai**, chahe aap ghar me ho ya nahi. Aapke phone par bhi message aata hai.
- **Rasoi me roti jale aur alarm 20 baar baje,** to phone par 20 message nahi aate. Ek aata hai, phir "×19 aur baar".
- **Aag (CRITICAL) wala message kabhi line me peeche nahi rehta.**
- **Alarm ki line ka ek taar kharab ho jaye,** tab bhi baaki alarm chalte rehte hain.

## Hamare project me
- **Kaun alert banata hai:**
  - **core:** reconcile mismatch, order ka UNKNOWN me atakna, purana signal, Delta login fail.
  - **signal-service:** signal expire hona.
  - **gateway khud:** har 5 second risk ko dekhta hai, chahe koi terminal khula ho ya nahi. Kill, resume aur limit breach ke alert yahin se bante hain.
- **Kabhi kho na jaye:**
  - core aur signal-service alert ko **outbox** me usi transaction me likhte hain jisme asli ghatna hui. Kafka band ho to alert outbox me intezaar karta hai.
  - Gateway Kafka se alert padhta hai. Database band ho to wo dobara koshish karta hai, aur alert ko "ho gaya" tabhi maanta hai jab wo save ho jaye.
  - Ek hi alert do baar aaye to uske `event_id` se pehchaan kar ek hi baar rakhta hai.
- **Terminal me:**
  - Alerts panel aur top bar me ghanti.
  - Ghanti un WARN aur CRITICAL alerts ko ginti hai jo aapne abhi tak nahi dekhe.
  - Phone par ghanti dabane se Alerts tab khulta hai.
- **Telegram par:** sirf WARN aur CRITICAL jaate hain, aur sirf problems aur kill/resume. Har trade ki khabar nahi.
  - Ek hi code 5 minute me baar-baar aaye to ek message aur ek "×N more" jaata hai.
  - CRITICAL line me sabse aage lagta hai.
  - Telegram band ho to sirf log hota hai, baaki kuch nahi rukta.
  - Token kabhi log me nahi aata.
- **Telegram chalu karna:** BotFather se bot banao. Bot ko ek message bhejo. Chat id nikalo. Phir dono values `.env` me daalo. Poore steps `../0034-alerts-and-telegram.md` ke runbook me hain.

Formal record: `../0034-alerts-and-telegram.md`.
