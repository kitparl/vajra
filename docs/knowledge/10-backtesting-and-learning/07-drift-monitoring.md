# Drift monitoring: kya aaj ka data training jaisa hai?

## Chhota sa example pehle
Ek mausam wala model sirf garmiyon ke data par train hua. Usne seekha: "35 degree ho to baarish nahi hogi." Ab sardi aa gayi, temperature 10 degree hai. Model ne aisa data kabhi dekha hi nahi, phir bhi wo confident jawab dega, aur shayad galat.

Isko **drift** kehte hain: model ke input ka "roop" badal gaya. Model ko pata nahi chalta, isliye humein bahar se naapna padta hai.

## Naapte kaise hain (PSI)
1. Training ke time har feature ke values ko 10 barabar hisson (bins) me baanto. Har bin me ~10% data.
2. Live me pichhle 200 decisions ke values ko **unhi bins** me daalo.
3. Dekho har bin ka hissa kitna badla. Is badlaav ka ek number nikalta hai: **PSI** (Population Stability Index).

Example: training me "volatility" ke har bin me 10% tha. Aaj 60% values sabse upar wale bin me hain. PSI bada aayega.

| PSI | Matlab |
|---|---|
| 0.1 se kam | ok, data waisa hi hai |
| 0.1 se 0.25 | warn, thoda badla hai, nazar rakho |
| 0.25 se zyada | alert, data kaafi alag hai |

Ye bands duniya bhar me chalne wale andaaze hain. Hamare data par abhi tune nahi kiye.

## Hamare project me
- research-service model train karte waqt har feature ki "reference" (bins aur har bin ka hissa) bana leti hai aur export bundle ke `manifest.json` me likh deti hai.
- signal-service bundle ke saath reference load karti hai. Wo research ki table nahi padhti, aur research uski table nahi padhti (data ownership).
- `GET /api/v1/shadow/drift` har feature ka PSI aur status batata hai. 200 se kam decisions ho to `insufficient_data`. Kyun? Thode data par PSI apne aap ucchalta hai: 50 values par bina kisi badlaav ke bhi lagbhag har baar "alert" aa jaata. Isliye poora window bharne tak hum faisla nahi sunate.
- Alert aaye to `SHADOW_DRIFT` WARN, din me ek baar se zyada nahi (Telegram spam nahi hoga).
- **Drift sirf chetavni hai.** Ye koi signal, order, risk limit ya promotion nahi rokta. Faisla insaan ka hai: model ko promote na karo, ya naye data par dobara train karo.
- Purane models (is feature se pehle wale) ke paas reference nahi hai: status `no_reference`, sab kuch waise hi chalta hai. Naya version train aur export karo to reference mil jaayega.
