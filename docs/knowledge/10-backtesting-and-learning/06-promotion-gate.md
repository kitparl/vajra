# Promotion gate: model ko agle step par kab bhejna hai

## Chhota sa example pehle
Naya driver ek hafte bagal wali seat par baitha (shadow). Ab sawal hai: use steering milni chahiye?

Hum ye "dil se" decide nahi karte. Ek **checklist** hai:
- kam se kam 30 mod dekhe? (kam data par bharosa nahi)
- kam se kam 14 din ho gaye?
- jahan wo "rukne" ko bola, wahan trade waqai kharab the? jahan "jaane" ko bola, wahan behtar?
- kitni baar system me error aaya?

Checklist poori ho, tab bhi steering **apne aap nahi milti**. Malik (aap) ek button dabate ho.

## Hamare project me
- Checklist ek chhota code hai: `promotion_gate.py`. Isme koi ML nahi, har baar same input par same jawab.
- Saari 7 checks: model load hai, version sahi hai, trades kaafi, din kaafi, ALLOW ka P&L negative nahi, ALLOW ka **per trade** P&L BLOCK se behtar, errors kam.
- Per trade kyun? Agar ALLOW me 30 trade hain aur BLOCK me 60, to total P&L ki tulna anyay hoti hai.
- `GET .../gate` sirf report dikhata hai. `POST .../promote` tab hi status `shadow` se `paper` karta hai jab gate pass ho, aur har promotion ka record (poori report ke saath) `research.model_promotion` me rehta hai.
- Gate ka data signal-service se API ke through aata hai. Research-service uski table seedha nahi padhti (data ownership).
- Ye sirf `shadow -> paper` hai. `paper -> live` abhi nahi bana, aur risk limits ko model kabhi nahi chhuta.
