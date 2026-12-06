# Meta-labeling aur walk-forward: model ko imaandari se kaise parkhein

## Chhota sa example pehle
Socho ek dost hai jo har baar "abhi khareed lo!" bolta hai. Uski 100 me se sirf 15 salaah sahi nikalti hain.

Tum use bandh nahi karte. Tum ek **doosra dost** rakhte ho jiska kaam bas itna hai: jab pehla dost bole "khareed lo", tab doosra mausam dekhkar bole "haan, lo" ya "nahi, rehne do".

Doosra dost kabhi khud se trade nahi karta. Wo sirf **mana kar sakta hai**.

Yahi **meta-labeling** hai:
- pehla dost = hamari SMA strategy
- doosra dost = regime filter model

## Label kya hai?
Har baar jab SMA ne BUY bola (aur hamare paas position nahi thi), wo ek **sample** hai.
- Agar us trade se fees kaatne ke baad **munafa** hua, label = 1.
- Nahi to label = 0.

Model seekhta hai: "kis tarah ke bazaar me SMA ka BUY kaam karta hai?"

## Features: sirf peeche dekhna
Model ko wahi cheezein dikhti hain jo us minute tak ho chuki thi:
- pichhle 15/60/240 minute ka return
- kitna utaar-chadhaav (volatility)
- bazaar seedha chal raha hai ya ghoom raha hai (efficiency)
- dono SMA ka gap, slow SMA ki dhalaan, din ka ghanta

Aage ki ek bhi candle use karna = **lookahead** = dhokha. Isliye ek test hai: baad ki candle badlo, features nahi badalne chahiye.

## Walk-forward: exam se pehle paper leak nahi
Galat tareeka: poore 90 din par train karo, phir unhi 90 din par check karo. Ye vaisa hai jaise exam ke sawaal pehle se ratt lo, phir 100% laao.

Sahi tareeka, **walk-forward**:
1. 30 din par padhao (train).
2. Agle 7 din par exam lo (test). Ye din model ne kabhi nahi dekhe.
3. Ek hafta aage khisko, phir se.

```
din:   1 ........ 30 | 31..37
       [  train    ] [ test ]
              8 ........ 37 | 38..44
              [  train    ] [ test ]
```

**Purge:** agar training ka koi trade test ke shuru hone tak band nahi hua tha, to use hata do. Warna uska label test ke dino ka bhavishya "jaanta" hai.

## Hamare project me
- Code: `research_service/regime_filter.py`, features `vajra_strategies/features.py`.
- Har run `research.experiment` me likha jaata hai, **fail ya kharab run bhi**. Taaki baad me koi chupke se "sabse achha" chun ke na dikhaye.
- Model `research.model_version` me `candidate` ban ke save hota hai, file `research-artifacts/` me, sha256 ke saath.

## Pehla nateeja (60 din out-of-sample, BTCUSD)
| | Bina filter | Filter ke saath |
|---|---|---|
| Trades | 1,066 | 138 |
| Net P&L | −157.68 | −26.26 |
| Win rate | 15.4% | 20.3% |

**Seedhi baat:** filter ne nuksaan lagbhag 83% kam kiya, zyada tar kam trade karke. Par strategy **ab bhi ghate me hai**. Filter kharab strategy ko kam kharab banata hai, munafe wali nahi.

Isliye ye model abhi sirf `candidate` hai. Live tak pahunchne ke liye shadow, paper aur gate paar karna padega (dekho `02-self-learning-loop.md`).

Formal record: `0035-regime-filter-walk-forward-and-model-registry.md`.
