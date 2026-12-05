---
title: Terminal se kill-switch
topic: risk-management
level: beginner
---

# Terminal se kill-switch

## Chhota example
Ghar ka main switch sochiye. Aag lagne par aap ek jhatke me poore ghar ki bijli band kar dete ho.
- **Switch hamesha haath ki pahunch me ho.** Lift bandh ho ya bulb fuse ho, main switch phir bhi kaam kare.
- **Galti se na dabe.** Isliye uspar ek dhakkan hota hai jise pehle kholna padta hai.
- **Switch dabane ke baad meter dekho.** Sach me bijli gayi ya nahi, ye meter batata hai, switch ki position nahi.

## Hamare terminal me
- **Kill switch button** top bar me hamesha dikhta hai, phone par bhi har tab se. Live connection toota ho tab bhi chalta hai, kyunki ye seedha REST call hai.
- **Dhakkan:** dabane par ek dialog khulta hai. Usme bilkul `KILL` type karna padta hai (bade akshar), tabhi Confirm chalta hai. `kill` ya `KILLX` se kaam nahi chalega. Reason likhna optional hai, kyunki ghabrahat me type karna mushkil hota hai.
- **Andar kya hota hai:** gateway risk-service ko bolta hai. Risk trading rok deta hai, phir core se khule orders cancel karwata hai aur positions band (flatten) karwata hai. Har kadam risk aur gateway dono ke audit me likha jaata hai, jaise "terminal (pranshu): …".
- **Meter dekhna:** dialog ka sandesh risk ke **jawab** se banta hai, button se nahi:
  - "Trading halted. Positions flattened." — sab theek.
  - "Flatten NOT confirmed — check positions." (laal) — trading ruki, par positions band hone ki pakki khabar nahi aayi. Positions khud dekho.
  - "Kill status unknown — risk unavailable. Retry." — risk tak baat nahi pahunchi. Retry safe hai, kyunki dobara kill karne se kuch bura nahi hota.
- **Halt ke dauran:**
  - top bar me **Resume** bhi aa jaata hai. Resume karne ke liye `RESUME` type karna padta hai.
  - Order ticket ka Confirm band ho jaata hai.
  - Agar koi order chala bhi jaaye, to risk use `RISK_REJECTED HALTED` kar deta hai.
- **Risk screen:** halted hai ya nahi, ye likha hua dikhta hai. Jab risk se jawab na mile, tab "Status unknown" dikhta hai, kabhi jhootha "Trading active" nahi. Saath me kill-switch ka itihaas, limits (sirf dekhne ke liye) aur haal ke rejections dikhte hain.

Formal record: `../0033-risk-screen-and-terminal-kill-switch.md`.
