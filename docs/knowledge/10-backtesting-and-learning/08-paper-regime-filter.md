# Paper trading mein regime filter

Maan lo SMA bolta hai ki BTCUSD kharido. Model ka score 0.42 hai aur threshold 0.50. Is candle par BUY ruk jaata hai. Agli baar score 0.50 aaye toh BUY signal jaa sakta hai. Risk service phir bhi mana kar sakti hai.

## Shadow aur paper mein farq

Shadow ek diary rakhta hai. Usmein likhta hai ki kaunsi trade rokta aur candles ke hisaab se uska kya nateeja hota. Paper mode mein filter ON ho toh BLOCK ka matlab hai ki us BUY ka signal Kafka par gaya hi nahi. Paper trading mein paisa simulated hai.

## Kaunsa model chalta hai?

Gate pass hone ke baad operator model promote karta hai. Phir paper bundle copy karke export se mila SHA-256 alag setting mein daalta hai. Ye file ki pehchaan hai. Agar kisi ne threshold badal diya toh pehchaan match nahi hogi. Restart ke baad hi naya model load hota hai.

## Kuch galat hua toh?

- Model load nahi hua, history kam hai ya score galat hai toh naya BUY skip hoga. Wajah audit mein milegi aur warning aayegi.
- Pehle se position khuli hai toh SMA ka SELL model ka intezaar nahi karega. Risk checks waise hi rahenge.
- Kafka mein message atka aur tab tak core ka mode badal gaya toh paper ka signal testnet par execute nahi hoga.

## Vajra mein kaise dekhein?

Signal-service ke `/api/v1/paper/summary` se loaded version aur us export ke counts milte hain. `/api/v1/paper/decisions` mein recent scores, threshold aur wajah milti hai. ALLOW se sirf itna pata chalta hai ki filter ne haan bola. Order fill hua ya nahi, woh signal ID se core mein check karo.
