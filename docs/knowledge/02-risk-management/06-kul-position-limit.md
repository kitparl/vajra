---
title: Kul position limit
topic: risk-management
level: beginner
---

# Kul position limit

## Chhota example
Maa ne bola: "har dukaan se 500 rupaye tak ka udhaar le sakte ho". Aapne 4 dukaanon se 500-500 le liya. Har dukaan ka niyam sahi raha, par ghar par **2000 ka udhaar** chadh gaya. Isliye ek aur niyam chahiye: "sab milakar 700 se zyada nahi".

## Hamare project me
Pehle sirf har symbol ki limit thi: 5 contract. Char symbols par ek saath kul 650 USD tak khul sakta tha. Ab doosra niyam bhi hai: **sab milakar 150 USD**.

- **USD me ginte hain, contract me nahi.** 1 BTC contract lagbhag 49 USD ka hai, 1 ETH contract lagbhag 16 USD ka.
- **Long aur short judte hain, kat-te nahi.** BTC me 49 USD long aur ETH me 16 USD short = 65 USD khula. Dono ek saath ulta ja sakte hain.
- **Jo order abhi bhara nahi, wo bhi ginte hain.** Udhaar ki parchi likh di to wo bhi udhaar hai, chahe saamaan kal aaye.

## Example number ke saath
| Khula hai | Naya order | Kul | Nateeja |
|---|---|---|---|
| 1 BTC (49) + 1 ETH (16) | BUY 1 BTC (49) | 114 | Chalega |
| 2 BTC (98) + 1 ETH (16) | BUY 1 BTC (49) | 163 | Mana: `TOTAL_EXPOSURE_LIMIT` |
| 3 BTC (147), ek BUY 1 ETH bhara nahi (16) | SELL 1 BTC | kam hoga | Chalega |

## Teen baatein yaad rakho
- **Position band karna is limit se nahi rukta**, chahe bhav badhne se kul 150 ke upar chala gaya ho. Ek hi khaas haalat hai: us symbol ke khule SELL order pehle se aapki position se bade hon. Tab pehle wo order cancel karo.
- **Ye kill-switch nahi hai.** Bas wo ek order mana hota hai, baaki trading chalti rehti hai.
- **Bhav pata nahi to nayi position nahi** (`EXPOSURE_UNKNOWN`). Bina bhav ke USD ka hisaab ho hi nahi sakta.

Formal record: `../0059-total-exposure-limit.md`.
