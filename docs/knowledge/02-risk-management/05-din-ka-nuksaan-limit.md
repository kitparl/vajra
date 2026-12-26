---
title: Din ka nuksaan limit
topic: risk-management
level: beginner
---

# Din ka nuksaan limit

## Chhota example
Aap mele me 500 rupaye lekar gaye aur ghar par bol kar aaye: "aaj 100 se zyada nahi haarunga". 100 haarte hi dost aapka haath pakad kar bahar le aata hai. Us waqt aap khud ye faisla nahi le paate, kyunki dimaag bolta hai "bas ek baar aur". Isliye limit **pehle se** tay hoti hai, aur rokne wala **koi aur** hota hai.

## Hamare project me
- **Limit:** 10 USD ek din me. Din UTC ka hai, yaani subah **05:30 IST** se agli subah 05:30 tak.
- **Kya gina jaata hai:** band trades ka nafa-nuksaan + khuli position ka abhi ka nafa-nuksaan - fees.
- **Dost kaun hai:** `risk-service`. Wo har minute dekhta hai, kisi order ka intezaar nahi karta.

| Haalat | Kya hota hai |
|---|---|
| Nuksaan 10 USD se kam | Sab normal chalta hai |
| Nuksaan 10 USD ya zyada | Kill-switch khud dabta hai: orders cancel, position band, trading ruki, alert |
| Aapne usi din Resume kiya | Nayi position phir bhi nahi khulegi (`DAILY_LOSS_LIMIT`). Band karna chalta hai |
| Agla din (05:30 IST) | Ginti zero se. Par Resume **aapko** karna hai, khud nahi hota |
| P&L pata nahi (taaza bhav nahi mila) | Nayi position nahi (`DAILY_PNL_UNKNOWN`), band karna chalta hai. 5 minute tak aisa rahe to alert |

## Example number ke saath
Subah se band trades me -4 USD, khuli position abhi -5.50 USD, fees 0.60 USD.
Total = -4 - 5.50 - 0.60 = **-10.10 USD**, to agle check par trading ruk jaayegi.

## Do baatein yaad rakho
- **Ye deewar nahi, chowkidaar hai.** Check har minute hota hai. Bhav ek minute me bahut gir jaaye to nuksaan 10 USD se zyada ho sakta hai.
- **Laptop band tha tab bhi hisaab chalta hai.** Position khuli chhod kar laptop 2 din band raha, to un dono din ka nuksaan us din gina jaata hai jis din laptop khulta hai.

## Terminal me kahan dikhega
Risk panel me: `Today: -1.27 of -10 USD`. Aadhi limit se peela, limit par laal. P&L pata na ho to `Today: unknown`.

Formal record: `../0057-daily-loss-limit.md`.
