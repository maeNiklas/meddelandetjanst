# Meddelandetjänst

En enkel tjänst för att ta emot personer + meddelanden, granska och redigera dem
i ett gränssnitt, och därefter godkänna och skicka dem vidare till ett externt
verktyg via en webhook.

Byggd helt med Pythons standardbibliotek – **inga beroenden att installera**.

## Köra

```bash
cd meddelandetjanst
python3 server.py
```

Öppna sedan **http://localhost:8000** i webbläsaren.

- Data sparas i `data.json` (skapas automatiskt).
- Byt port med miljövariabeln `PORT`, t.ex. `PORT=9000 python3 server.py`.

## Gränssnittet

- **Personlista till vänster** – klicka på en person för att se hens meddelanden.
- **Höger sida** – personens bakgrund samt varje meddelande i en redigerbar ruta.
  - Välj kanal (📧 E-post eller 💼 LinkedIn).
  - **Spara ändringar** sparar redigeringen.
  - **Godkänn & skicka** sparar först och POST:ar sedan meddelandet till webhooken.
- **Webhook-URL** ställs in högst upp till höger och sparas på servern.

## Skicka in data (HTTP API)

Skicka en person eller en lista av personer till `POST /api/people`.
Varje person måste ha 1–10 meddelanden.

```bash
curl -X POST http://localhost:8000/api/people \
  -H "Content-Type: application/json" \
  -d '[
    {
      "name": "Anna Svensson",
      "email": "anna@exempel.se",
      "background": "VD på Acme AB. Träffades på konferens i mars.",
      "messages": [
        "Hej Anna! Kul att ses på konferensen.",
        {"channel": "linkedin", "text": "Vill gärna koppla upp här på LinkedIn."}
      ]
    }
  ]'
```

Ett meddelande kan anges antingen som en **sträng** (blir e-post) eller som ett
**objekt** `{"channel": "email"|"linkedin", "text": "..."}`.

## API-översikt

| Metod & väg                       | Beskrivning                                            |
|-----------------------------------|--------------------------------------------------------|
| `POST /api/people`                | Skicka in person(er) med meddelanden                   |
| `GET  /api/people`                | Hämta alla personer och deras meddelanden              |
| `PUT  /api/messages/{id}`         | Redigera ett meddelande (`text`, `channel`)            |
| `POST /api/messages/{id}/send`    | Godkänn & skicka meddelandet till webhooken            |
| `GET  /api/settings`              | Hämta inställningar (webhook-URL)                      |
| `POST /api/settings`              | Spara webhook-URL                                      |

## Webhook-format

När ett meddelande godkänns POST:as följande JSON till den inställda webhook-URL:en.
Tjänsten markerar meddelandet som **skickad** om webhooken svarar med 2xx, annars
**misslyckades** (med felmeddelande synligt i gränssnittet).

```json
{
  "message_id": "2061744e6b27",
  "person": {
    "id": "e2a6bdea52bc",
    "name": "Anna Svensson",
    "email": "anna@exempel.se",
    "background": "VD på Acme AB. ..."
  },
  "message": { "channel": "email", "text": "Hej Anna! ..." },
  "approved_at": "2026-06-07T08:15:56Z"
}
```

Koppla in ditt riktiga distributionsverktyg genom att peka webhook-URL:en mot
det verktygets endpoint. Webhook-URL kan också förvälja via miljövariabeln
`DISTRIBUTION_WEBHOOK_URL` innan första start.

## Statusar för meddelanden

- **Utkast** – inte skickat (även efter en redigering återställs det till utkast).
- **Skickad** – levererat till webhooken (2xx-svar).
- **Misslyckades** – webhooken svarade med fel eller gick inte att nå.
