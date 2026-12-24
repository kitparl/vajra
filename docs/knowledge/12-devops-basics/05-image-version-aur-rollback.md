---
title: Image ka version, rollback aur log rotation
topic: devops-basics
level: beginner
---

# Image ka version, rollback aur log rotation

## Chhota example
Dawai ki do sheeshi hain aur dono par sirf "dawai" likha hai. Nayi wali se tabiyat bigdi, to purani kaun si thi? Pata hi nahi.
Sheeshi par **batch number** ho to turant purani wali utha sakte ho. Docker image ka **tag** wahi batch number hai.

## Hamare project me
- Image ka naam: `vajra/core-service:3.11.2`. Aakhri hissa version hai.
- Laptop par `VAJRA_VERSION` nahi dete, to tag `dev` hota hai. Roz ka kaam pehle jaisa hi hai.
- Naye version me gadbad ho to purane version wali image dobara chala dete hain. Isi ko **rollback** kehte hain.

## arm64 aur amd64
Processor ki do alag bhashayein samjho. Mac `arm64` bolta hai, zyada tar VPS `amd64`. Mac ke liye bani image aisi VPS par nahi chalegi, isliye VPS ki image alag se banate hain.
- Java ki jar aur UI ki files dono jagah chalti hain, isliye unhe Mac apni tez speed se banata hai.
- Python ki kuch libraries processor ke hisaab se banti hain, isliye wo image `amd64` ki nakal (emulation) me banti hai.

## Log rotation
Diary me roz likho aur purane panne kabhi na phaado, to ek din almaari bhar jaayegi. Docker ke logs bhi aise hi disk bharte hain. Ab har service ke sirf 3 files rehte hain, 10 MB ke; sabse purani apne aap hat jaati hai.

## Yaad rakho
Is badlav ke baad pehli baar `scripts/compose.sh up` sab containers naye banayega. Usse pehle `.env` me `SHADOW_MODEL` aur `SHADOW_MODEL_HOST_DIR` hone chahiye, warna shadow band ho jaayega.

Formal record: `../0044-versioned-images-for-the-vps.md`.
