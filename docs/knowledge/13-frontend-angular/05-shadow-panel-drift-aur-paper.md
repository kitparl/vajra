# Shadow panel: drift aur paper filter screen par

## Chhota sa example pehle
Ek dukaan me naya cashier training par hai. Malik ko teen cheezein dekhni hain:
1. Cashier ne bagal me baith ke kya kaha hota (shadow).
2. Kya aaj ke grahak waise hi hain jaise training me the, ya festival ki bheed hai (drift).
3. Jahan cashier ko asli counter diya gaya, wahan usne kya kiya (paper filter).

Pehle ye teeno baatein peeche ke kamre ke register me likhi thi. Dekhne ke liye andar jaana padta tha. Ab ek hi board par saamne lag gayi hain.

## Hamare project me
- Terminal ke **Shadow** panel me ab teen hisse hain: SHADOW, DRIFT, PAPER FILTER.
- UI kabhi signal-service se seedha baat nahi karta. Gateway (dvara) teen naye **sirf padhne wale** raste deta hai: `/shadow/drift`, `/paper/summary`, `/paper/decisions`. Login zaroori hai.
- **Har hissa alag se load hota hai.** Agar paper wala data nahi aaya, to sirf us hisse me "Paper filter unavailable" likha aata hai. Shadow aur drift dikhte rehte hain. Ek toota hissa poori screen kharab nahi karta.
- Status shabdon me likhe hain (`ok`, `warn`, `alert`, `BLOCK`, `ERROR`), sirf rang se nahi. Rang na dikhe tab bhi samajh aaye.
- Panel se koi button nahi dabta. Model export, promote ya on/off karna ab bhi operator ka kaam hai, screen sirf dikhati hai.
- **Sabak:** pehli screen ka JavaScript (initial bundle) 500 kB ki seema ke bilkul paas hai (~498.9 kB). Naya code lazy chunk me daala, jo panel khulne par hi load hota hai. Aage ka UI kaam bhi isi tarah socha jaaye.
