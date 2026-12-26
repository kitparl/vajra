# Doosra exchange: Deribit testnet

## Chhota example
Aapki dukaan ka maal ek hi mandi se aata tha. Ab aapne doosri mandi bhi jod li. Do baatein zaroori hain:
1. Ek mandi band ho to doosri ka kaam na ruke.
2. Har bori par likha ho ki kis mandi ki hai, warna wazan aur daam mix ho jaayenge.

Vajra mein pehli mandi **Delta** hai, doosri **Deribit testnet**.

## Kaise kaam karta hai
- **Alag kaamgaar:** har exchange ke quotes, candles aur instruments ke apne jobs hain. Deribit atka to Delta chalta rehta hai.
- **Bori par naam:** har order aur position apne instrument ka id yaad rakhti hai, isliye contract size, tick aur P&L hamesha sahi exchange ke lagte hain.
- **Sirf paper:** Deribit par abhi asli test order nahi jaata, API key bhi nahi chahiye.

## Rate limit kya hai
**Example:** Ticket counter wala kehta hai "ek second mein ek hi sawaal poochho". Zyada poochha to thodi der jawab band.

Deribit quotes ke liye lagbhag 1 call per second deta hai. Hamare 2 symbols hain, isliye hum har **4 second** mein poochhte hain. Mana ho jaye to 5 second rukte hain. Quote 10 second tak taaza maana jaata hai, to ek baar chookne se kuch nahi bigadta.

## Contract size
Deribit ka apna ETH contract sirf 0.0001 ETH ka hai, lagbhag 16 cent. Risk ek order mein 1 contract hi deta hai, to itne chhote sauda se kuch pata nahi chalta. Isliye hamne 1 contract = 0.01 ETH rakha, bilkul Delta jaisa (BTC mein 0.001).

## Chalu ya band karna
`infra/compose/.env` mein `DERIBIT_TESTNET=enabled` ya `disabled`, phir `core-service` dobara start.

**Band karne se pehle Deribit ki paper positions close karo.** Quote ke bina unhe koi band nahi kar sakta, kill switch bhi nahi.

## Binance kyun nahi
Pehle Binance demo chuna tha, par Jio uske naam block karta hai. Block ko ghumakar nikalna sahi nahi, isliye exchange badal diya.

Formal record: `../0055-second-exchange-deribit-testnet.md`.
