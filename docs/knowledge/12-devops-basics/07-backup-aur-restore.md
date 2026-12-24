---
title: Backup aur restore
topic: devops-basics
level: beginner
---

# Backup aur restore

## Chhota example
Ghar ki chaabi ki ek copy banwayi aur usi ghar ke andar rakh di. Ghar band ho gaya to copy bhi kisi kaam ki nahi.
Backup bhi aisa hi hai: **doosri jagah** par ho tabhi kaam ka hai. Aur copy ko taale me **lagakar dekhna** padta hai ki khulti hai ya nahi.

## Hamare project me
1. **Roz ki copy:** VPS subah 8 baje (IST) database ka dump banata hai.
2. **Doosri jagah:** laptop roz 10 baje use `~/vajra-backups` me le aata hai.
3. **Taala khol kar dekhna:** `scripts/check-backup.sh` dump ko ek khaali database me daalta hai aur har table ki ginti milata hai.

36 ghante se naya backup na mile to Mac par notification aata hai. Yaani chup rehna matlab sab theek hai, tabhi jab laptop wala kaam install ho.

## Ginti kaise milti hai jab data badal raha ho?
Bheed ki ginti karni ho to chalte logon ko nahi, ek **photo** ko gino. Database bhi ek pal ki "photo" (snapshot) deta hai. Dump aur ginti dono usi photo se bante hain.

## Restore kab?
- Naya version database badal kar fail ho jaaye aur purane par lautna ho.
- VPS kharab ho jaaye aur naye par sab wapas lana ho.

Restore pehle abhi ke data ka bhi dump le leta hai. Phir naya database **bagal me** banata hai, ginti milata hai, aur tabhi purane ki jagah lagata hai.

## Yaad rakho
- `.env` backup me nahi hai. Use password manager me rakho.
- VPS mar jaaye to zyada se zyada 24 ghante ka data jaayega.

Formal record: `../0046-database-backup-and-restore.md`.
