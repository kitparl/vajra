# Shadow mode: model ko bina khatre ke asli bazaar me parkhna

## Chhota sa example pehle
Ek naya driver hai. Use seedha steering nahi dete. Pehle wo **bagal wali seat** par baithta hai. Asli driver gaadi chalata hai, aur naya driver har mod par bas likhta hai: "main yahan brake lagata" ya "main yahan nikal jaata".

Ek hafte baad dono milkar notebook kholte hain:
- jahan naya driver brake lagata, wahan asal me kya hua?
- jahan wo nikal jaata, wahan kya hua?

Agar uske faisle achhe nikle, tab use steering milti hai.

Yahi **shadow mode** hai:
- asli driver = hamari SMA strategy
- naya driver = regime filter model

## Hamare project me kya hota hai
1. **Export:** laptop par model registry se ek "bundle" banta hai: model file (`model.skops`) aur ek `manifest.json`. Manifest me version, file ka fingerprint (sha256) aur SMA settings hoti hain. Registry me model ka status `shadow` ho jaata hai.
2. **Copy:** bundle `models/shadow/` folder me jaata hai. Signal-service ise sirf **padh** sakti hai.
3. **Jaanch:** start par signal-service jaanchti hai:
   - fingerprint sahi hai?
   - SMA settings wahi hain?
   - features ki list wahi hai?

   Kuch bhi galat ho, to shadow band ho jaata hai, trading waise hi chalti hai, aur terminal me alert aata hai.
4. **Har minute:** pehle asli signal ka kaam poora hota hai. Uske **baad** shadow apna hisaab karta hai:
   - SMA ne BUY bola, to model probability batata hai: ALLOW ya BLOCK.
   - Agle SELL par trade ka nateeja nikalta hai, bilkul backtest wale niyam se (agli candle ka open, slippage, fees).
5. **Shadow panel:** terminal me teen line dikhti hain:

```
                 trades   net P&L   win
would ALLOW        12      -1.20    25%
would BLOCK        71      -9.85    14%
all                83     -11.05    16%
```

## Isme kya padhna hai?
- Agar **BLOCK wale trades ka P&L kharab** hai aur ALLOW wale ka behtar, to model sahi pakad raha hai.
- Agar dono barabar hain, to model kuch kaam ka nahi kar raha.

Ye number slice 3 ke "gate" ka saboot banenge. Gate paas karne ke baad hi model paper trading me sach me trade rokega.

## Kuch zaroori baatein
- **Shadow kabhi trade nahi rokta.** Wo sirf likhta hai.
- **Shadow apni alag "kaagazi" position rakhta hai.** Asli position se nahi judta. Isliye risk ne koi order roka, tab bhi shadow ka hisaab nahi bigadta.
- **Kharab model file:** VPS par pickle file load nahi hoti, sirf skops, aur wo bhi fingerprint milne ke baad. Isliye bigdi ya chhedi hui file koi code nahi chala sakti.
- **Naya model:** naya bundle copy karo aur signal-service dobara start karo. Bina restart ke model badalna (hot-swap) nahi hota, taaki saaf rahe ki kab kaunsa model chala.

## Laptop so gaya to?
Socho naya driver beech safar me so gaya, par gaadi me **dashcam** laga tha. Jaagne par wo recording shuru se dekhta hai aur har mod par apna faisla likhta hai. Shart ek hi: wo recording ko **aage badha kar nahi dekhta**, warna cheating hogi.

Shadow bhi ab yahi karta hai. Laptop jaagne par core chhooti candles bhar deta hai, aur shadow ek-ek karke unhe dekhta hai (7 din tak peeche). Pehle wo sirf sabse nayi candle dekhta tha, isliye 37 me se sirf 3 BUY likhe gaye the.

Do baatein yaad rakho:
- Asli ya paper trade kabhi late nahi lagta. Ye sirf shadow ki notebook hai.
- Model deploy hone se **pehle** ke BUY notebook me nahi aate.

Formal record: `0036-shadow-mode-for-the-regime-filter.md`, `0043-shadow-catches-up-after-downtime.md`.
