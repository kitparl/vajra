# Lamba aur Asli Data

**Example:** naye driver ko sirf December ki subah, khaali sadak par chalate dekha. Kya bolo ge ki wo achha driver hai? Nahi. Barsaat, bheed aur raat me bhi dekhna padega.

Strategy bhi aisi hi hai. 4 mahine me BTC zyada time gira. Us data par "fail" ya "pass" dono adhoore jawab hain.

## Hamne kya kiya
- Delta India ke **asli market** ki 1-minute candles, February 2024 se, BTC aur ETH ki.
- Sirf **padhne** ke liye. API key nahi, order nahi. Paper trading ab bhi testnet par hai.
- Data `research.market_candle` table me hai, sirf laptop par.

## Ek seekh: khaali jagah hamesha khaali nahi hoti
Dukaan subah 10 baje pehli bikri karti hai. Aapne poocha "aaj ka hisaab do" to register 10 baje se shuru hua. Iska matlab yeh nahi ki dukaan 9 baje band thi.

Delta bhi aisa karta hai: jis minute trade nahi hua, wo pichhla price deta hai, **par pehle trade ke baad se hi**. Isliye hum ek din pehle se maangte hain aur extra kaat dete hain.

## Testnet ka price kabhi-kabhi jhootha hota hai
Testnet practice ka market hai, wahan nakli paise se koi bhi ajeeb order laga deta hai. 23 October 2026 ko testnet par BTC 163,116 dikha, jabki asli price 81,814 tha. BTC ke lagbhag 2.7% minute asli price se 1% se zyada door the.

Isliye strategy asli data par parkhenge. Testnet yeh jaanchne ke liye hai ki **system** sahi chalta hai, yeh nahi ki **munafa** hoga.

## Volume 0 wali candle
Us minute kisi ne kharida-becha nahi. Price likha hai, par us par order bhar jaata, iski guarantee nahi. 2024 ke shuru me aisi candles zyada hain, isliye wahan ka achha result thoda kam maanna.

Formal record: `../0050-production-candle-history-for-research.md`.
