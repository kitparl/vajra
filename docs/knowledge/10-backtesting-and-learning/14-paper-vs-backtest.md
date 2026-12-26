# Paper vs Backtest: Kya Practice Match Sach Bol Raha Hai?

**Example:** coach ne plan banaya, 100 gend par 100 shot. Practice mein khiladi ne sirf 8 khele. Un 8 mein wo theek khela, par 92 par wo maidan mein tha hi nahi. Kya aap use asli match mein bhejoge?

Backtest coach ka plan hai, paper trading practice match hai. Yeh report dono ko ek-ek trade milakar dekhti hai.

## Report kya batati hai
1. **Kitne trades pakde:** entry aur exit dono usi minute par hon tabhi ginte hain.
2. **Fill ka kharcha:** jis daam par trade hona tha, usse kitna mehenga pada.
3. **Mile hue trades ka net:** paper aur backtest saath-saath, fees kaat kar.

## Trade chhoota to kyun?
| Report mein | Matlab |
|---|---|
| `service off` | Laptop band tha ya so raha tha, saboot ke saath |
| `already long` | Paper pehle se kharid kar baitha tha, dobara kaise kharide |
| `refused` | Risk ne ya system ne order mana kiya |
| `other exit` | Kharida sahi, becha kisi aur minute par |
| `no signal, reason unknown` | Wajah ka record nahi hai |

**Saboot kahan se?** Shadow model jaagne ke baad purane minute bhi check karta hai aur likhta hai ki kab check kiya. Kaam 10:00 ka aur check 14:00 par? Matlab 10 baje service band thi.

## "Asli paise ke layak?" Paanch shartein
28 din, 1% se kam gayab candles, 90% trades pakde, fill 2 bps se zyada mehenga nahi, aur fees ke baad munafa. Ek bhi fail to **NO**. Shartein pehle likhi gayi hain, taaki nateeja dekhkar koi unhe badal na de.

YES aaye to bhi kuch apne aap chalu nahi hota.

## Pehla nateeja: NO
485 mein se sirf 39 trades pakde (8%). Jab service chal rahi thi tab kaam sahi hua. Par SMA khud dono taraf nuksaan mein hai: laptop 24 ghante chale tab bhi jawab NO hi rahega.

Formal record: `../0056-paper-vs-backtest-report.md`.
