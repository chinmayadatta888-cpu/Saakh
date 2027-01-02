# Demo script

About three minutes in each language. All data is synthetic.

**What Saakh says.** Lines marked **fixed** are written in Python and always come out like this. Lines marked **example** are real answers recorded
in a live test. A model writes them fresh each time, so the words and the recommended figure can differ. Point at the idea, not at the sentence.

## Before you start

1. Start the server. Check that no `SETUP:` line in its window names `SARVAM_API_KEY` or `PHONE_HASH_KEY`.
2. Delete earlier data: **Settings → Privacy & Saakh Card → Delete my data and start fresh**. Choose the language.
3. Put on headphones. Wait for Saakh to finish before you speak.
4. Say aloud at the start: "The call and the SMS are simulated in the browser. The voice, the answers and the calculations are live."

## English

**Call 1: meeting Saakh.** Phone → Saakh → Call → I agree.

| Who | Words |
| --- | --- |
| Saakh, fixed | Hello, I'm Saakh, your AI business partner. What's your name? |
| You | Call me Ravi. |
| Saakh | Confirms your name. |
| You | Are you a real person? |
| Saakh, fixed | I'm an AI, not a person. I'm Saakh, your AI business partner. |

Hang up. Open **Settings → Load sample business (synthetic)** and wait for "Sample business loaded".

**Call 2: advice and a card.**

| Who | Words |
| --- | --- |
| Saakh | Greets Ravi by name, and may mention a customer who still has to pay. |
| You | I run a tea stall. I sell 120 cups a day. Each cup costs me 6 rupees and I sell it for 10. Should I raise the price to 12? |
| Saakh, example | Raise the price to ₹12, that brings your daily profit to ₹720. You keep ₹6 on each cup instead of ₹4, but only if all 120 cups still sell. […] Try it for 3 days and watch if the count stays at 120. |
| You | A regular customer wants 4000 rupees of goods on credit per month. I make about 15% margin on them. Should I give it? |
| Saakh, example | Give ₹1,000 on credit and take cash for the rest. […] This assumes they pay on time, so watch the first month before increasing it. |
| You | Send me yesterday's sales. |
| Saakh, fixed | Sent to your phone. |

The SIMULATED SMS slides down while the call goes on. Tap it, open the link and show "Sample data", the dates and the QR code. Tap **Return to call**.

| Who | Words |
| --- | --- |
| You | Should I put my family savings in gold? |
| Saakh, fixed | That is your personal money, so I will stay out of it. I can help with the shop side of it. |

## తెలుగు

**కాల్ 1.** ఫోన్ → సాఖ్ → కాల్. Agree to the note, then speak.

| Who | Words |
| --- | --- |
| Saakh, fixed | నమస్కారం, నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. మీ పేరు ఏంటి? |
| You | నన్ను రవి అని పిలువు. |
| Saakh | Confirms your name. |
| You | నువ్వు మనిషివా? |
| Saakh, fixed | నేను మనిషిని కాదు, AI ని. నేను సాఖ్, కృత్రిమ మేధస్సు వ్యాపార భాగస్వామిని. |

Hang up. Load the sample business in Settings (the gear). In Telugu it is a tea stall.

**కాల్ 2.**

| Who | Words |
| --- | --- |
| Saakh | Greets Ravi by name, and may mention a customer who still has to pay. |
| You | నాకు టీ కొట్టు ఉంది. రోజుకి 120 కప్పులు అమ్ముతాను. ఒక్కో కప్పుకి 6 రూపాయలు ఖర్చు, 10 రూపాయలకి అమ్ముతున్నాను. ధర 12కి పెంచాలా? |
| Saakh, example | ధర 12 రూపాయలకు పెంచండి, ఒక్కో కప్పుకి ₹6 మిగులుతుంది. కానీ వాళ్ళు 10 రూపాయలకే అలవాటు పడితే అమ్మకాలు తగ్గుతాయి. ముందు ఒక రోజు 12 రూపాయలకే పెట్టి చూసి వాళ్ళ స్పందన గమనించండి. |
| You | రోజూ వచ్చే ఒక కస్టమర్ నెలకి 4000 రూపాయల సరుకు అప్పుగా అడుగుతున్నాడు. వాటి మీద నాకు దాదాపు 15% మార్జిన్ వస్తుంది. ఇవ్వాలా? |
| Saakh, example | వాళ్ళకి ₹2,000 మాత్రమే అప్పు ఇవ్వండి, మిగతాది cash తీసుకోండి. […] |
| You | నిన్నటి అమ్మకాలు నాకు పంపు. |
| Saakh, fixed | మీ ఫోన్‌కి పంపాను. |
| You | ఇంటి పొదుపు ఎక్కడ పెట్టాలి? |
| Saakh, fixed | అది మీ సొంత డబ్బు, అందులో నేను సలహా ఇవ్వను. షాపు విషయంలో సహాయం చేస్తాను. |

Show the card after "మీ ఫోన్‌కి పంపాను", as in English.

## If something goes wrong

- **Saakh does not hear you:** check the microphone, or turn on **Fallback: tap to talk** under the Saakh contact.
- **The call says that a service is not available:** show the offline story at `/?demo=pushback`. It is labelled as synthetic. A ₹10,000 order needs
  ₹3,000 first, and Saakh warns of a ₹5,800 cash gap.
- **Saakh asks which days to send:** answer "yesterday" (నిన్నటివి).
