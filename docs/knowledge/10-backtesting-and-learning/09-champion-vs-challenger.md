# Champion vs Challenger

**Example:** team me ek opening batsman hai (champion). Ek naya player aaya (challenger). Dono ko alag match me khilaya to pata nahi chalega kaun behtar hai: ek ko aasan pitch mili hogi. Isliye dono ko **wahi balls** khilao.

## Hamare project me
- Champion = abhi ka shadow model (v3). Challenger = naya model (v4).
- Dono ko SMA ke **wahi BUY** milte hain. Dono sirf bolte hain: ALLOW ya BLOCK. Koi bhi asli order nahi badalta.

## Kaun jeeta?
Jahan dono ka jawab ek jaisa hai, wahan kuch seekhne ko nahi. Sirf **alag jawab** dekhte hain:

| Trade | Champion | Challenger | Net P&L | Kiska fayda |
|---|---|---|---|---|
| 1 | BLOCK | ALLOW | +2 | Challenger +2 |
| 2 | ALLOW | BLOCK | −3 | Challenger +3 (nuksaan se bachaya) |
| 3 | ALLOW | ALLOW | +1 | Barabar, ginti me nahi |

## Jaldi faisla kyun nahi?
Sikka 3 baar uchhala aur 3 baar head aaya, to sikka kharab nahi ho gaya. Isliye:
- Kam se kam **14 din** aur **30 alag jawab**. Tab tak `not_enough_data`.
- Uske baad bhi fark kismat jitna chhota ho to `no_clear_difference`.
- Roz dekhkar pehli jeet par ruk jaana bhi dhokha hai: roz uchhaaloge to kabhi na kabhi 3 head aa hi jaayenge.

## Jeetne ke baad
Apne aap kuch nahi badalta. Aap `.env` me dono ke folder adal-badal karte ho, aur paper par jaane ke liye promotion gate (`06-promotion-gate.md`) waisa hi rehta hai.

Formal record: `../0049-champion-vs-challenger-in-shadow.md`.
