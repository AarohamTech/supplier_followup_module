"""Writes synthetic call transcripts (in the speech recogniser's style) for comparing task-extraction
models. Each call gets <name>.transcript.json + <name>.json (metadata) + <name>.expected.json.

    python tools/make_test_calls.py OUT_DIR

Call date for all: Monday 2026-12-14 10:30 IST, so "tomorrow", "Friday" etc. have exact answers.
"""
import json
import os
import sys

CALL_START_UTC = "2026-12-14T05:00:00Z"  # 10:30 IST, Monday

CALLS = [
    dict(name="01_cement_order", contact="Patil Builders", direction="incoming", text=[
        "हॅलो नमस्कार साहेब मी पाटील बोलतोय पाटील बिल्डर्स मधून",
        "हा बोला पाटील साहेब कसे आहात",
        "बरं आहे ते आपल्या वाकड च्या साईटवर सिमेंट पाहिजे होतं दोनशे बॅग",
        "हो मिळेल ना कोणत्या ब्रँडचं पाहिजे",
        "अल्ट्राटेक चालेल रेट काय लावणार तुम्ही",
        "रेट मी तुम्हाला उद्या सकाळी पाठवतो व्हाट्सअप वर लिस्ट",
        "ठीक आहे आणि डिलिव्हरी पुढच्या सोमवार पर्यंत झाली पाहिजे साईटवर",
        "हो सोमवार पर्यंत करतो काळजी करू नका",
        "आणि मागचं पेमेंट पण पेंडिंग आहे ना पन्नास हजार",
        "हो ते मी या आठवड्यात करतो शनिवार पर्यंत",
        "ठीक आहे चला ठेवतो",
    ], expected=[
        "Send UltraTech cement rate list on WhatsApp — due 2026-12-15",
        "Deliver 200 bags UltraTech to Wakad site — due 2026-12-21",
        "(optional) Follow up ₹50,000 pending payment from Patil — by 2026-12-19",
    ]),
    dict(name="02_supplier_dispatch", contact="Sharma Steel Traders", direction="outgoing", text=[
        "हॅलो शर्मा जी नमस्कार मी हरिओम टेक मधून बोलतोय",
        "हा बोलिए",
        "तो आपला पी ओ दोन हजार सहाशे सत्तावीस सहा हजार दोनशे एकवीस चा माल कुठपर्यंत आला",
        "माल तयार आहे साहेब पॅकिंग चालू आहे",
        "डिस्पॅच कधी करणार आम्हाला साईटवर अर्जंट आहे",
        "बुधवारी डिस्पॅच करतो पक्का आणि एल आर नंबर व्हाट्सअप करतो डिस्पॅच झाल्यावर",
        "ठीक आहे बुधवारी मी फोन करतो परत",
        "हो चालेल",
    ], expected=[
        "Follow up with Sharma Steel on dispatch + LR number for PO 2627-006221 — due 2026-12-16",
    ]),
    dict(name="03_callback", contact="Kulkarni Enterprises", direction="incoming", text=[
        "हॅलो हा मी कुलकर्णी बोलतोय ते कोटेशन बद्दल बोलायचं होतं",
        "हा बोला",
        "आता मी मीटिंग मध्ये आहे तुम्ही जेवणानंतर फोन करू शकता का",
        "हो मी तीन वाजता करतो फोन",
        "ठीक आहे तीन वाजता थँक यू",
    ], expected=[
        "Call Kulkarni back about the quotation — today 2026-12-14 15:00",
    ]),
    dict(name="04_damaged_bags", contact="Deshmukh Constructions", direction="incoming", text=[
        "हॅलो साहेब ते काल जो माल आला त्यातल्या वीस बॅग ओल्या होत्या",
        "अरे बापरे खराब झाल्या का",
        "हो पूर्ण दगड झालंय सिमेंट वापरता येणार नाही आम्हाला रिप्लेसमेंट पाहिजे",
        "ठीक आहे मी उद्या आमचा माणूस पाठवतो बघायला आणि वीस बॅग बदलून देतो",
        "लवकर करा काम थांबलंय",
        "हो उद्या सकाळीच पाठवतो",
    ], expected=[
        "Send someone to Deshmukh site to inspect 20 wet bags — due 2026-12-15, HIGH",
        "Replace the 20 damaged cement bags — HIGH",
    ]),
    dict(name="05_social_chat", contact="Rahul", direction="incoming", text=[
        "काय रे कसा आहेस",
        "मस्त तू सांग",
        "काल मॅच पाहिली का काय खेळला रे तो",
        "हो जबरदस्त होती शेवटच्या ओव्हर ला",
        "बरं ते लग्नाला येतोयस ना पुढच्या महिन्यात",
        "हो नक्की येणार",
        "चल भेटू मग बाय",
    ], expected=[]),
    dict(name="06_payment_promise", contact="Shree Ganesh Hardware", direction="incoming", text=[
        "नमस्कार साहेब ते आमचं पेमेंट पेंडिंग आहे एक लाख वीस हजार",
        "हो माहिती आहे मला",
        "दोन महिने झाले साहेब आम्हाला पण पुढे द्यायचे असतात",
        "बरं ऐका मी शुक्रवारी साठ हजार ट्रान्सफर करतो आणि बाकीचे एकतीस तारखेला",
        "पक्का ना",
        "हो पक्का",
    ], expected=[
        "Transfer ₹60,000 to Shree Ganesh Hardware — due 2026-12-18 (Friday)",
        "Pay remaining ₹60,000 — due 2026-12-31",
    ]),
    dict(name="07_gst_and_invoice", contact="Joshi Traders", direction="incoming", text=[
        "हॅलो साहेब तुमचा जीएसटी नंबर पाहिजे होता बिल साठी",
        "हा लिहून घ्या सत्तावीस ए बी सी डी ई एक दोन तीन चार एफ एक झेड पाच",
        "हा मिळाला धन्यवाद",
        "आणि मागच्या महिन्याचं इन्व्हॉइस कॉपी ईमेल वर पाठवा ना",
        "हो आत्ताच पाठवतो",
    ], expected=[
        "Email last month's invoice copy to Joshi Traders — today 2026-12-14",
        "(NOT a task: GST number — already given during the call)",
    ]),
    dict(name="08_transport_hinglish", contact="Mehta Infra", direction="outgoing", text=[
        "हॅलो मेहता जी गाडी कल सुबह सात बजे निकलेगी आपके साइट के लिए",
        "अच्छा ठीक है ड्रायव्हर का नंबर भेज दो",
        "हो ड्रायव्हर चा नंबर मी तुम्हाला मेसेज करतो",
        "और रस्ता खराब है साइट पर पहले बता देना ड्रायव्हर को",
        "हा ठीक है मी सांगतो त्याला",
    ], expected=[
        "Send driver's phone number to Mehta — today/2026-12-15 before 07:00",
        "Brief driver about the bad road at Mehta's site — before 2026-12-15 07:00",
    ]),
]


def main(out: str) -> None:
    os.makedirs(out, exist_ok=True)
    for c in CALLS:
        segs, t = [], 1.0
        for line in c["text"]:
            dur = round(1.2 + 0.35 * len(line.split()), 1)
            segs.append({"start": round(t, 1), "end": round(t + dur, 1), "text": line})
            t += dur + 0.6
        base = os.path.join(out, f"Call {c['name']}")
        with open(base + ".transcript.json", "w", encoding="utf-8") as f:
            json.dump({"file": f"Call {c['name']}.m4a", "duration_sec": round(t, 1), "processing_sec": 0,
                       "text": " ".join(c["text"]), "segments": segs}, f, ensure_ascii=False, indent=1)
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump({"contact_name": c["contact"], "phone_number": "+910000000000",
                       "call_direction": c["direction"], "call_started_at": CALL_START_UTC}, f, indent=1)
        with open(base + ".expected.json", "w", encoding="utf-8") as f:
            json.dump(c["expected"], f, ensure_ascii=False, indent=1)
    print(f"wrote {len(CALLS)} calls to {out}")


if __name__ == "__main__":
    main(sys.argv[1])
