Voi explica functionalitatile switch-ului unitar, incepand cu momentul in care e pornit.

La pornire, iau timpul initilal, pentru a-l folosi ca referinta in trimiterea pachetelor PSTP. Initializez apoi interfetele si le pun pe toate in starea FORWARDING, pana cand converge algoritmul STP si se creeaza arborele. Fiecare switch isi calculeaza bridge_id-ul, se pune pe sine ca root_bridge si initializeaza root_port si root_cost cu valori corespunzatoare cazului in care el e root, pentru ca momentan asa e
Apoi se porneste un thread speparat, care va gestiona trimiterea pachetelor HPDU si PPDU. Pachetele se cinstruiesc folosind functiile auxiliare si se trimit astfel:
- HPDU la fiecare 3 secunde
- PPDU continuu in primele 5 secunde si ulterior la fiecare 3 secunde 
Inapoi in main, dupa pornirea threadurilor se face un while True pentru a primi pahcete continuu si se gestioneaza dupa tipul pachetelor:
### pachete hpu
- doar se primesc pentru a asigura starea link-ului, specificandu-se in cerinta ca switchurile nu pot pica, nu e necesara verificarea pprimirii periodice a acestor pachete
### pachete ppdu
- se extrag datele din pachet si in cazul in care s-a primit un root_bridge_id cu prioritate mai mare, atunci switchul care a primit acest pachet modifica valorile propriilor variabile pentru a isi pierde calitatea de root
- dupa procesarea pachetului, verifica daca bridge_id-ul sau e cel al rootului, adica daca a ramas root sau nu; in cazul in care e root, toate forturile raman in starea FORWARDING, altfel, blocheaza porturile care duc spre alte switch-uri, in afara de cel spre root (pentru a crea arborele)
### cadre normale
- parsez headerul si extrag informatiile necesare
- in cazul in care frame-ul vine de la un host, are vlan_id = -1, asa ca parsez fisierul de configurare si ii pui vlanul corespunzator, apoi apelez functia de forward (din acest moment o sa explic cum functioneaza forwardingul)
- invat in tabela CAM doar daca acel port e in starea FORWARDING
- pentru a judeca ce fac in legatura cu tagul .1q, am nevoie sa stiu in primul rand tipul de interfata de pe care a venit frame-ul (trunk sau access), iar apoi verific tipul de adresa
#### unicast
- daca vlanurile sau extended vlanurile sunt diferite, nu trimit pachetul si doar fac drop
- verific tipul de interfara (o extrag din tabela CAM) si apoi trimit frame-ul la functia de prepare frame, care adauga, scoate sau lasa extensia .1q daca e cazul si verifica si extensia de vlan pentru a se asigura ca frame-ul poate fi trimis, iar apoi trimite (daca link-ul corespunzator e in starea FORWARDING)

- daca totusi nu stiu interfata, caut toate interfetele valide (in afara de cea de pe care am primit si de cele in starea BLOCKED), le marchez ca trunk sau access si apelez prepare_frame (cu flag False pentru a nu verifica extensia) si trimit

#### multicast/broadcast
- aici intai caut interfetele valide, le ignor pe cea de pe care am trimis si pe cele BLOCKED, fac prepare la frame cu flagul de verificare extended vlan pe False si trimit


### STP STATES
- in pptx-ul din folder

se tirmit pachete la primul ping pe toate porturile pentru ca inca nu sunt intrari in tabela CAM, dar la celalalt ping nu e nevoie, pentru ca deja au aparut acele intrari 
![ex1](pics/ex1.jpg)

ex2
se trimite de la h0 la h2 (sunt in aceleasi extended vlan), dar nu de la h0 la h1 (extended vlanuri diferite)
![ex2](pics/ex2.jpg)

ex3
se vede ca se trimit pachetele ppdu si ca sunt recunoscute de wireshark
![ex3](pics/ex3.jpg)


### Decizii de implementare
- tabela CAM e un dictionar de tip mac -> (port, vlan_id), pentru ca e important sa stiu daca pe un port pot sa trimit spre un anumit vlan sau nu
- starile folosite pentru STP sunt FORWARDING si BLOCKING
-se mentioneaza in cerinta ca se garanteaza ca switch-urile nu se stirca si link-urile raman active,deci nu se verifica primirea periodica de pachete PPDU sau HPDU
- port_id-ul se calculeaza ca prioritatea 128 (pe primii 8 biti) si numarul portului pe restul de 8 biti
- de asemenea, conform standardului 802.1D-2004, `IEEE Standard for Local Area Network MAC(Media Access Control) Bridges` (./sources/802.1D), pag 153, am pus valorile:
    - message age = 0
    - max age = 20
    - forward delay = 15
    - hello time = 2



### autoevaluare
- consider ca implementarea mea este una buna si robusta, care functioneaza in toate cazurile ce pot sa apara in aceasta topologie specifica. Defectele pe care le sesizez au legatura ori cu faptul ca nu am inteles din prima anumite aspecte ale cerintei, ceea ce a facut codul sa fie ceva mai greu de citit/urmarit (codul modificat ulterior nu are cum sa fie la fe de bine structurat ca acela care e scris cum a fost gandit de la inceput) si legat de faptul ca este o rezolvare (asa cum se cere in cerinta) specifica acestei tpoplogii (nu implemeteaza tiebreakers cand sunt 2 legaturi intre 2 switch-uri, nu ia in calcul cazul in care un switch sau un link se strica)
