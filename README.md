# Automatizace

Panel v levém menu Home Assistantu, ve kterém si naklikáš automatizaci ve čtyřech krocích. Tato verze ovládá světla, zásuvky a vypínače, další zařízení přibudou.

1. **Zařízení.** Světla, zásuvky a vypínače najdeš podle názvu nebo místnosti a kliknutím přidáš do seznamu. Všechno se zapne a vypne společně.
2. **Spouštěč.** Stejným hledáním přidáš senzory pohybu, tlačítka, nebo obojí. U více senzorů zvolíš, zda stačí kterýkoliv, nebo musí hlásit pohyb všechny, a to zvlášť pro zapnutí a vypnutí. Zapnutí pohybem můžeš omezit na rozsah osvětlení v luxech.
3. **Scény.** Pro každou denní dobu jas a barva, nebo hotová scéna z Home Assistantu. Scény jde zkopírovat z jiné automatizace, kopie jsou samostatné. Čas je pevný, nebo podle západu slunce s posunem. U samotných zásuvek se nastavují jen časy, kdy má pohyb zapínat.
4. **Vypnutí.** Prodleva bez pohybu a volba, zda vypínat i to, co zapneš ručně.

## Instalace

Potřebuješ Home Assistant 2026.10 nebo novější.

**Přes Marketplace (Home Assistant 2026.11 a novější)**

1. Otevři **Nastavení → Marketplace → Add from link**.
2. Vlož `https://github.com/radekkupr/ha-lighting-automation` a nainstaluj.
3. Restartuj Home Assistant.
4. V **Nastavení → Zařízení a služby → Přidat integraci** vyber **Automatizace**.

**Ručně**

Zkopíruj složku `custom_components/lighting_automation` do `config/custom_components/`, restartuj Home Assistant a pokračuj bodem 4.

V levém menu se objeví položka **Automatizace**. Vidí ji jen správci.

Tlačítko **Duplikovat** v přehledu vytvoří kopii s předponou COPY. Kopie je vypnutá, aby stejná zařízení neřídily dvě automatizace najednou.

Než novou automatizaci zapneš, vypni původní automatizace, které ovládají stejná zařízení.

**Aktualizace ze starší verze:** uložené automatizace zůstanou, jen se převedou na nový formát. Ve starší verzi je pak už nejde načíst, takže si před aktualizací udělej zálohu.

## Jak se chová

- Pohyb v době bez scény světlo nerozsvítí. Tlačítko v té době použije vlastní barvu a jas.
- Když začne jiná denní doba a světlo svítí, plynule přejde na novou scénu.
- Po ručním zhasnutí rozsvítí hned další pohyb. U senzorů ze Zigbee2MQTT stačí, když pohyb zopakují. Ostatní musí mezitím ohlásit klid.
- V přehledu je u každé automatizace vidět, co udělala naposledy, nebo proč nic nezapnula. Upozorní i na senzor, který hlásí pohyb bez přestávky déle než půl hodiny.
- Automatizace v přehledu seřadíš přetažením za úchyt u názvu, na kartě i v levém menu, na klávesnici šipkami nahoru a dolů.
- Na mobilu je každá automatizace jeden řádek s vypínačem. Klepnutím se rozbalí podrobnosti a tlačítka.
- Když automatizaci uložíš nebo zapneš během pohybu, zareaguje hned.
- Osvětlení se kontroluje jen ve chvíli, kdy senzor ohlásí pohyb. Pokud senzor osvětlení nehlásí hodnotu, světlo se rozsvítí.
- Zásuvky se chovají stejně jako světla, jen nemají jas a barvu. Tlačítko je zapne kdykoliv, i mimo nastavené časy.
- Vypínače, které jsou jen nastavením jiného zařízení (například dětský zámek), se nenabízejí.
- „Další scéna“ platí do zhasnutí nebo do začátku další denní doby.
- Scéna, kterou posun západu slunce během roku vytlačí, se ten den přeskočí. Například „západ slunce až 17:30“ platí jen v zimě.

Integrace řídí zařízení sama a v seznamu automatizací Home Assistantu nic nevytváří.

## Probliknutí předchozí barvy

- **Žárovky v Zigbee2MQTT s volbou `execute_if_off`** dostanou barvu už zhasnuté a rozsvítí se rovnou správně. Integrace tuto volbu v žárovce sama zapne. V kroku Zařízení je u nich napsáno „barvu umí přijmout zhasnuté“.
- **Ostatní žárovky** se při změně barvy nejdřív rozsvítí na 2 % ve správné barvě a za 0,35 sekundy přejdou na plný jas. Předchozí barva tak může být vidět jen velmi slabě.
- **Hotové scény z Home Assistantu** se spouštějí tak, jak jsou, takže u nich předchozí barva probliknout může.
- Skupiny vytvořené v Zigbee2MQTT se chovají jako ostatní žárovky. Pro přípravu barvy vyber žárovky jednotlivě.

## Tlačítka

Nabízejí se zařízení, která mají v Home Assistantu spouštěče stisku (Zigbee2MQTT, ZHA a další), a entity typu událost. Zigbee2MQTT oznámí stisk Home Assistantu až po prvním použití, takže každý stisk nejdřív jednou vyzkoušej. Ovladač s více klávesami můžeš přidat vícekrát a každému přidání přiřadit jiné stisky.

## Vývoj

```
pip install -r requirements_test.txt
pytest
ruff check . && ruff format --check .
```

Testy potřebují Python 3.14.
