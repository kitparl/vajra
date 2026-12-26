---
title: SMA cross strategy aur hamara backtester
topic: backtesting-and-learning
level: intermediate
---

# SMA cross strategy aur hamara backtester

## Chhota example
Ek dukaan ki roz ki bikri ka do tarah ka average lo:
- **3 din ka average** (fast): jaldi badalta hai.
- **8 din ka average** (slow): dheere badalta hai.

Jab fast average slow ke **upar** chala jaye, to lagta hai bikri badh rahi hai, maal kharido (BUY). Jab fast wapas **neeche** aa jaye, to maal bech do (SELL). Yahi **SMA crossover** hai.

## Hamare project me
- Strategy sirf 1-minute ke **band ho chuke** candles dekhti hai. Default 20 aur 60 minute ka average hai.
- Ye sirf **long ya flat** rehti hai, 1 contract ke saath:
  - BUY tabhi karti hai jab position 0 ho.
  - SELL tabhi karti hai jab position 0 se zyada ho.
  - Short position par kuch nahi karti.
- **Ek hi code, do jagah:** `vajra_strategies` ka `SmaCross.decide()` live (signal-service) aur backtest (research-service), dono me chalta hai. Isliye "backtest me alag, live me alag" wala dhokha nahi ho sakta.

## SELL chhoot jaaye to?
**Example:** aapne alarm lagaya ki "5 baje dukaan band karni hai". 5 baje aap so rahe the. Uthe to 7 baje the. Kya aap kal 5 baje tak dukaan khuli chhodoge? Nahi, uthte hi band karoge.

- Pehle SELL sirf cross wali candle par hota tha. Laptop us waqt so raha ho, to position agle cross-down tak khuli rehti thi. Ek baar 48 minute ka trade lagbhag 37 ghante khula raha.
- Ab service wapas aate hi dekhti hai: position meri hai aur trend neeche hai? To turant SELL.
- **Mana kiya hua SELL dobara jaata hai.** Socho dukaan par saamaan lautane gaye aur counter band tha. Parchi kat gayi, par saamaan abhi bhi aapke paas hai, to thodi der baad phir jaoge. Waise hi SELL ka order mana ho jaaye aur long khula rahe, to 5 minute baad naya SELL jaata hai. Order ka pata na chale ya wo abhi bhar raha ho, to dobara nahi bhejte, warna do baar bik jaayega. (`../0058-refused-exit-is-sent-again.md`)
- **Chhoota hua BUY kabhi late nahi hota.** Late exit risk ghatata hai, late entry risk badhati hai.
- Haath se (terminal se) kholi hui position ko ye niyam nahi chhedta.

Formal record: `../0048-missed-exit-is-closed-late.md`.

## Lookahead se bachne ke niyam
1. **Signal aaya candle i par, to fill candle i+1 ke open par.** Jis candle par faisla liya, usi ke close par kharidna future dekhna hota.
2. **Sabse naya candle kabhi istemal nahi hota.** Core abhi chal rahe minute ko adhoora save karta hai, aur agle sync me sahi karta hai. Isliye sabse naya row shayad final nahi hai, aur uske pehle wale sab final hain.
3. **Bade gap par faisla nahi.** Agar zaroori candles `slow + 5` minute se zyada me faile hain (jaise outage ke baad), to `decide()` kuch nahi karta. Ye niyam bhi `decide()` ke andar hai, isliye live aur backtest ek jaisa skip karte hain.

## Kharcha (costs)
- Fee: har fill par `fee × size × contract_value × price`. Testnet par taker fee 0.05% hai.
- Slippage: 2 bps humesha hamare khilaf, yaani kharidne par thoda mehenga aur bechne par thoda sasta.
- **Funding abhi shamil nahi** hai, aur har result me `funding_included=false` likha hota hai.

## Pehla result (BTCUSD, 90 din)
- 1526 trades hue aur net −272.73 USD rahe, jisme fees 117.77 thi. Win rate 15.8% raha.
- **Matlab:** 1-minute par 20/60 SMA bahut baar ulta-pulta hota hai, aur fees hi sab kha jati hain. Is phase ka kaam raasta saabit karna tha, paisa banana nahi.

## Command
```
curl -X POST localhost:8092/api/v1/backtests -H "Content-Type: application/json" \
  -d '{"symbol":"BTCUSD","start":"2026-08-30T00:00:00Z","end":"2026-11-28T00:00:00Z"}'
```

Formal record: `../0028-sma-cross-strategy-and-backtester.md`.
