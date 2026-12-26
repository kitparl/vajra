---
title: Stop loss
topic: risk-management
level: beginner
---

# Stop loss

## Chhota example
Ghar me bijli ka **MCB** hota hai. Ek kamre me gadbad hui to sirf us kamre ka MCB girta hai, baaki ghar chalta rehta hai. Main switch tab girta hai jab poora ghar khatre me ho.

- **Stop loss** = ek kamre ka MCB. Sirf wo ek position band hoti hai.
- **Kill switch** = main switch. Sab band.

## Hamare project me
Har position ka stop uski average entry se **10% door** hai. SMA, momentum aur haath se kholi position, sabka ek hi niyam.

| Position | Entry | Stop | Kab band |
|---|---|---|---|
| BTC long | 50,000 | 45,000 | bhav 45,000 ya neeche |
| BTC short | 50,000 | 55,000 | bhav 55,000 ya upar |

Stop lagte hi:
1. Us symbol ke khule orders cancel hote hain.
2. Poori position ek order me band hoti hai.
3. Alert aata hai: `STOP_LOSS`.

Terminal ki Positions table me "Stop" column me ye bhav dikhta hai.

## 10 second kyun rukte hain?
Kabhi kabhi ek galat bhav aa jata hai, jaise 50,000 ke beech me achanak 1. Agar turant band kar dein to bina wajah nuksaan ho jayega. Isliye bhav **lagatar 10 second** stop ke paar rahe, tabhi band karte hain. Jaise darwaze ki ghanti ek baar bajne par nahi, do-teen baar bajne par uthte ho.

## 10% hi kyun?
Purane data me dekha ki stop kitni baar lagta. SMA ke 30,449 trades me 10% ek baar bhi nahi laga. Matlab ye strategy me dakhal nahi deta, sirf **emergency brake** hai. Is number ko profit dekh kar mat badalna, warna wo purane data ka ratta ban jata hai (overfitting).

## Momentum turant wapas kyun nahi khareedta?
Stop laga, position band. Usi raat momentum ka rule phir bol sakta hai "long". Turant khareed liya to stop ka fayda hi khatam. Isliye wo tab tak rukta hai jab tak uska rule ek baar "bahar" na bol de. Aap haath se band karo ya kill switch kare, tab bhi yahi niyam.

## Yaad rakho
- **Stop ka bhav pakka nahi hota.** Bhav achanak kood gaya to agle milne wale bhav par band hoga.
- **Core band hai to stop bhi band hai.** Laptop so gaya to koi nahi dekh raha. Asli paise se pehle exchange par bhi stop order rakhna zaroori hai.
- **Band na ho paye** to har 10 second me dobara koshish hoti hai aur `STOP_LOSS_NOT_CLOSED` alert aata hai.

Formal record: `../0060-stop-loss.md`.
