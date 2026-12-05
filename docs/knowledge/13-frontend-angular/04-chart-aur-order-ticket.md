---
title: Chart aur order ticket
topic: frontend-angular
level: intermediate
---

# Chart aur order ticket

## Chhota example: ek hi parchi do baar
Aap dukaan par phone se 1 kilo cheeni ka order dete ho. Call beech me kat jaati hai. Pata nahi dukaandaar ne order likha ya nahi.
- **Galat tarika:** phir se call karke kehna "1 kilo cheeni bhejo". Ho sakta hai 2 kilo aa jaaye.
- **Sahi tarika:** pehli call me hi ek **order number** bolo, jaise "order 4521". Call kate to dobara wahi number bolo: "order 4521 likha kya?" Dukaandaar dekh lega ki ye pehle se likha hai, aur dobara nahi bhejega.

Yahi **idempotency key** hai. Har order ka ek naya number (UUID) hota hai. Retry karte waqt **wahi number** jaata hai, isliye core naya order nahi banata aur purana order lauta deta hai (HTTP 200).

## Confirm step: "pakka bhejun?"
Pranshu ka faisla hai ki **har order par confirm hoga**. Phone par galti se tap ho jaana asli khatra hai.
1. Ticket bharo: side, MARKET ya LIMIT, size, aur LIMIT ho to price.
2. "Review order" dabao. Ek line dikhti hai jaise `SELL 1 BTCUSD MARKET · PAPER`. Jo likha hai, bilkul wahi jayega.
3. "Confirm" par hi order jaata hai. "Back" se wapas edit kar sakte ho.

**Hifazat ke niyam:**
- **Form locked:** confirm khula ho tab form edit nahi hota, taaki screen par kuch aur dikhe aur bheja kuch aur jaaye, aisa na ho.
- **Mode badal jaaye (PAPER se TESTNET):** confirm apne aap band ho jaata hai, aur "Mode changed … review it again" likha aata hai. Aap jo venue dekh kar confirm kar rahe the, order sirf wahin jaayega.
- **Mode UNKNOWN ho (core band):** Confirm aur Retry dono band rehte hain. Par order number (key) bacha rehta hai, taaki baad me retry safe rahe.
- **Network atak jaaye (503 ya 12 sec timeout):** "Status unknown … Retry is safe" likha aata hai. Is waqt Back button nahi hota, sirf do button hote hain:
  - **Retry:** wahi body aur wahi key jaati hai, isliye safe hai.
  - **"Discard — I checked orders":** order number chhod deta hai, par "Check orders" ki chetavni screen par bani rehti hai.
- **Core restart ke baad:** jab tak session dobara load na ho, mode UNKNOWN dikhta hai. Isse purana mode dekh kar naye venue par order nahi jaata. Result me core ka asli venue bhi likha aata hai.

## Cancel
Sirf khule orders (ACKED, PARTIALLY_FILLED, CANCEL_REQUESTED) par Cancel button dikhta hai, aur uska bhi apna confirm hota hai. Order abhi-abhi fill ho gaya ho to core 409 deta hai, aur wahi message wahin dikhta hai.

## Chart
- **Candles:** 1-minute candles, pichhle 24 ghante ki. Aakhri candle live quote se hilti hai, sirf dikhane ke liye.
- **SMA line:** default 20 candles ka average.
- **Hamare fills:** ▲ BUY aur ▼ SELL, aur sirf current mode wale venue ke.
- **Sabak 1:** chart ka dabba bina height-limit ke tha. Chart badhta to dabba badhta, aur dabba badhta to chart badhta. Ye loop chalta raha aur chart 7000 px tak lamba ho gaya. Ye sirf asli browser me dikha, tests me nahi. Ab dabbe ki height fix hai.
- **Sabak 2:** kisi browser ki ajeeb language setting (`en-US@posix`) par chart ke time labels crash ho rahe the. Ab galat locale par `en-IN` use hota hai.

Formal record: `../0032-chart-and-order-ticket.md`.
