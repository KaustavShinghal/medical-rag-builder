"""Build the fixed fictional test split and a separate source key. No ranking."""
from datetime import date
import json
from pathlib import Path
from random import Random
import sys


def histories(add):
    add(2023, """
0108|Right knee flexion|Intake, seated and unassisted, 88 degrees.
0111|Step count|Outdoor circuit with breaks, 850 steps.
0117|Left knee flexion|Seated reading at intake, 121 degrees.
0123|Right knee flexion|Seated without help, 95 degrees.
0128|Stair climbing|Used both handrails to get upstairs at home.
0202|Right knee extension|Active straightening lacked 5 degrees.
0206|Cycling|First session on a stationary bike, five minutes.
0211|Right knee flexion|With the therapist assisting, 108 degrees.
0213|Right knee flexion|Without help in the chair, 101 degrees.
0215|Stair climbing|Went down one flight sideways using the wall rail.
0218|Left knee flexion|Active measurement in the chair, 125 degrees.
0220|Cycling|Pedalled indoors for twelve minutes.
0226|Walking aid|Returned the borrowed cane to the centre.
0302|Right knee flexion|Seated, unassisted measurement of 106 degrees.
0306|Stair climbing|Went up the library stairs carrying a tote with one hand on the rail.
0310|Right knee flexion|Assisted bend at discharge, 116 degrees.
0315|Cycling|Rode a bicycle outdoors for the first time this year.
0322|Walking aid|Used a trekking pole on a gravel path.
----|Right knee flexion|Loose sheet lists a seated bend of 109 degrees without help.
!0328|Right knee flexion|A cousin recorded an unassisted bend of 119 degrees.
""", """
precision|8|What was the assisted right knee flexion in February?|The February assisted reading is distinct from the active one.
anchor|7 4 9|When did indoor pedalling begin, and what were the nearest dated unaided right knee bends on either side of that start?|The first indoor ride fixes the boundary and the January and February active entries supply its two neighbors.
paraphrase|10|How did I get downstairs in February?|Only the descent note describes the technique used going down.
pair|13 15|When did the cane go back and how did I manage the library stairs?|The return and the library ascent are recorded independently.
series|1 4 9|What were all my dated unassisted right knee flexion readings in January and February?|Both January seated readings and the February unaided one satisfy all filters.
""")
    add(2022, """
0403|Right ear ringing|A high whine lasted ten minutes after choir practice.
0406|Left ear ringing|Low hum on waking, gone before breakfast.
0411|Hearing aid|The right device was fitted with a small open dome.
0415|Right ear ringing|After choir rehearsal the sound persisted for half an hour.
0419|Hearing aid|A fresh battery cleared intermittent crackling on the right.
0423|Ear discomfort|Soreness behind the right ear while wearing glasses.
0427|Right ear ringing|Whistle at bedtime for twenty minutes on a quiet day.
0501|Ear protection|Collected custom earplugs for choir rehearsals.
0504|Left ear ringing|Buzzing for fifteen minutes after choir.
0509|Right ear ringing|After choir the tone faded within six minutes.
0513|Hearing aid|The right dome was exchanged for a medium closed one.
0517|Ear protection|A spare pair of foam plugs went into the music bag.
0521|Hearing aid|The right volume control was repaired.
0525|Right ear ringing|A faint tone lingered for three minutes after choir.
0603|Ear discomfort|Pressure in the left ear on the descent of a flight.
0608|Right ear ringing|Lasted forty minutes after a woodworking class.
0614|Hearing aid|The left device received a new wax filter.
0620|Ear protection|Ordered earmuffs for the workshop.
----|Right ear ringing|Rehearsal diary margin mentions a brief squeal after singing.
!0623|Right ear ringing|A fellow singer heard a hum for an hour after choir.
""", """
series|1 4 10|How long did the first three dated episodes of right ear ringing after choir last?|Only these first three right-sided entries follow singing, before the fourth in late May.
precision|9|What happened in the left ear after choir in May?|The side, activity and month identify one entry.
pair|8 18|When did I collect protection for singing and what did I order for the workshop?|Collection and workshop order each provide one requested fact.
anchor|11 13 14|On what date did the right earpiece tip change size, when was its volume control fixed, and how long did the first dated right-sided ringing after both last?|The exchange and repair establish both dates and the following rehearsal note gives the interval.
paraphrase|5|What got rid of the static in the device I use to hear?|The battery note alone links an action to clearing crackling.
""")
    add(2025, """
0701|Grip strength|Right hand, first dynamometer trial, 18 kg.
0703|Grip strength|Left hand, first dynamometer trial, 26 kg.
0708|Wrist pain|Right wrist ached after kneading bread.
0712|Pinch strength|Right thumb and index finger, 4 kg.
0717|Grip strength|Retest on the right side, 20 kg.
0721|Wrist brace|First wore the rigid support on the right at night.
0725|Studio work|Rolled slabs of clay for ten minutes.
0729|Wrist pain|Left wrist felt sore after lifting a bucket.
0802|Grip strength|Left hand on repeat testing, 27 kg.
0805|Studio work|First return to the potter's wheel, throwing a small bowl.
0809|Wrist pain|Right wrist hurt while turning a stiff door key.
0814|Grip strength|Right hand at the midmonth visit, 23 kg.
0818|Pinch strength|Right fingertip pinch on retest, 5 kg.
0821|Wrist brace|Switched from rigid to soft support for sleep.
0826|Studio work|Trimmed bowl bases on the wheel for twenty minutes.
0831|Grip strength|Right hand at discharge, 25 kg.
0904|Studio work|Applied glaze by brush while seated.
0911|Wrist pain|Right side briefly sore after pruning roses.
----|Grip strength|Home note lists a right-hand squeeze of 21 kg.
!0915|Grip strength|Studio partner recorded 31 kg with the right hand.
""", """
paraphrase|11|Which everyday object was hard to turn when my right side hurt in August?|Only the August pain entry identifies the object.
series|1 5 12|List the first three dated right-hand grip strength measurements, excluding pinch tests.|The two July right trials and first August right trial precede discharge.
precision|13|How much did the right fingertip pinch measure at the retest?|Only the repeat pinch test fits.
anchor|10 5 12|When did I resume throwing pottery and what were the closest dated right grip readings before and after that day?|The first wheel session anchors the two adjacent right-hand tests.
pair|14 15|What support did I switch to overnight and what clay task did I do on August 26?|The night support change and late August studio session are separate observations.
""")
    add(2024, """
0102|Sleep duration|Main sleep after a night shift lasted 5 hours.
0104|Nap duration|Slept for 45 minutes before starting work.
0107|Sleep duration|Main sleep on a day off lasted 8 hours.
0113|Sleep duration|Main sleep after the last night shift lasted 6 hours.
0117|Work schedule|Switched to the morning shift at the bakery.
0120|Sleep duration|Main sleep before a morning shift lasted 7 hours.
0125|Coffee intake|Two mugs, both before noon.
0129|Sleep interruption|A delivery buzzer woke me just before dawn.
0203|Nap duration|Slept on the bus for 25 minutes after work.
0207|Sleep duration|Main sleep before an early morning bakery shift lasted 6.5 hours.
0212|Work schedule|Started taking Wednesdays off.
0215|Coffee intake|Swapped the afternoon espresso for decaf.
0219|Sleep interruption|A rattling window woke me twice overnight.
0225|Sleep duration|Main sleep on a day off lasted 9 hours.
0302|Nap duration|Rested on the sofa and slept for 35 minutes.
0307|Sleep duration|Main sleep before a morning shift lasted 7.5 hours.
0311|Sleep interruption|A passing lorry woke me once.
0318|Work schedule|Moved from mornings to the afternoon shift.
----|Sleep duration|Diary scrap lists 4 hours after a night shift.
!0320|Sleep duration|A coworker slept for 10 hours before a morning shift.
""", """
anchor|5 4 6|When did I switch to mornings, and how long did I sleep in the last dated main sleep before the change and the first one after?|The rota change fixes the date between the two nearest main sleeps.
pair|12 13|What coffee change and what cause of interrupted sleep did I record in February?|Two February notes independently identify a drink change and a disturbance.
precision|9|How long was the nap on the bus?|Only one nap happened in transit.
paraphrase|8|What woke me up around daybreak in January?|The January interruption gives the only dawn disturbance.
series|6 10 16|Give all the dated main sleep durations before early morning work, one each for January, February and March.|One pre-morning shift record per month fits, excluding naps and days off.
""")
    add(2023, """
0902|Reading tolerance|Printed books with old glasses, 15 minutes before blur.
0905|Screen tolerance|Laptop work with old glasses, 35 minutes before blur.
0909|Eye discomfort|Dryness on the right after a long bus journey.
0913|Reading tolerance|Printed books with old glasses, 20 minutes before blur.
0918|Glasses|Picked up new reading glasses with a blue frame.
0921|Reading tolerance|Printed books with new glasses, 30 minutes before blur.
0926|Screen tolerance|Laptop work with new glasses, 40 minutes before blur.
0930|Eye discomfort|Left eye felt gritty after gardening.
1003|Glasses|Had the nose pads adjusted to stop slipping.
1007|Reading tolerance|Printed books with new glasses, 45 minutes before blur.
1012|Screen tolerance|Tablet use with new glasses, 25 minutes before blur.
1017|Lighting|Added a clip-on lamp to the music stand.
1021|Reading tolerance|Sheet music with new glasses, 35 minutes before blur.
1025|Eye discomfort|Both eyes watered in a windy courtyard.
1102|Reading tolerance|Printed books with new glasses, 55 minutes before blur.
1108|Lighting|Replaced the bulb in the bedside lamp.
1113|Screen tolerance|Laptop work with new glasses, 50 minutes before blur.
1117|Glasses|The left hinge was tightened.
----|Reading tolerance|An undated bookmark notes an hour with printed books before blur.
!1126|Reading tolerance|A book club member read for 90 minutes with new glasses before blur.
""", """
pair|12 13|What did I add to my music stand, and how long could I read the score before it went blurry?|The lighting entry and the music reading entry cover different details.
paraphrase|9|What was adjusted to keep the frames from sliding down?|The adjustment for slipping is separate from the hinge repair.
series|6 10 15|For each dated printed-book trial with new glasses, how long did clear reading last?|Three new-glasses print sessions qualify, excluding sheet music and screens.
anchor|5 4 6|When did I collect the blue frames and what were the nearest dated printed-book times on either side of pickup?|Pickup and the two adjacent print trials are required.
precision|11|How long did the tablet screen stay clear in October?|The October screen trial specifies the tablet.
""")
    add(2021, """
0302|Peak flow|Morning at home, 410 L/min.
0304|Peak flow|Evening at home, 455 L/min.
0307|Cough|Dry cough while sweeping the garage.
0312|Peak flow|Morning at home, 425 L/min.
0315|Air filter|Installed a portable unit in the bedroom.
0318|Peak flow|Evening at home, 460 L/min.
0321|Peak flow|Morning at home, 435 L/min.
0326|Cough|Coughed on the steep section of the canal walk.
0402|Peak flow|Morning at the clinic, 450 L/min.
0406|Walking distance|Canal towpath circuit, 3 km.
0411|Peak flow|Morning at home, 440 L/min.
0414|Air filter|Changed the bedroom unit's cartridge.
0418|Cough|Short spell after shaking out a dusty rug.
0422|Peak flow|Evening at home, 470 L/min.
0427|Peak flow|Morning at home, 445 L/min.
0503|Air filter|Moved the portable unit into the study.
0507|Walking distance|Hill trail loop, 4 km.
0512|Peak flow|Morning at the clinic, 465 L/min.
----|Peak flow|Undated chart shows a home morning result of 430 L/min.
!0517|Peak flow|A housemate logged 490 L/min at home one morning.
""", """
precision|9|What was my April peak flow at the clinic?|Only one April measurement took place at the clinic.
series|1 4 7|What were my three dated morning peak flow measurements at home in March?|The three March morning home values exclude evening readings.
paraphrase|13|What had I just cleaned when I started coughing in April?|Only the April episode names the item being cleaned.
pair|8 10|Where along the canal did I cough, and how far was my recorded towpath circuit?|The location and the distance belong to two separate walk notes.
anchor|12 11 15|When was the cartridge replaced and what were the closest dated home morning flow readings before and after?|The maintenance date and adjacent home mornings exclude the evening measurement.
""")
    add(2024, """
0204|Ferritin|Community lab sample, 29 ng/mL.
0208|Hemoglobin|Community lab sample, 13.1 g/dL.
0210|Exercise tolerance|Paused at the second bridge during a river walk.
0221|Serum iron|Community lab sample, 81 ug/dL.
0305|Ferritin|Hospital lab sample, 32 ng/mL.
0310|Blood donation|First donation of the year at the town hall.
0316|Hemoglobin|Hospital lab sample, 12.6 g/dL.
0320|Exercise tolerance|Finished the river walk with a stop at the boathouse.
0327|Ferritin|Community lab sample, 23 ng/mL.
0403|Serum iron|Hospital lab sample, 74 ug/dL.
0409|Diet diary|Added lentils to the usual lunchtime soup.
0418|Hemoglobin|Community lab sample, 13.0 g/dL.
0426|Ferritin|Hospital lab sample, 26 ng/mL.
0505|Exercise tolerance|Walked the entire river route without stopping.
0511|Diet diary|Packed roasted chickpeas for the afternoon snack.
0520|Ferritin|Community lab sample, 31 ng/mL.
0602|Blood donation|Second donation of the year at the mobile van.
0612|Hemoglobin|Community lab sample, 12.8 g/dL.
----|Ferritin|Loose community lab slip lists 27 ng/mL.
!0615|Ferritin|Another donor's community lab sample, 52 ng/mL.
""", """
anchor|17 18|When did I donate at the van and what was my next dated hemoglobin result?|The van encounter gives the date and a later specimen gives the first subsequent result.
paraphrase|8|Where did I take a break on my March stroll by the water?|One March walk note gives the stopping point.
precision|4|Which serum iron value did the community lab measure?|Only the February iron sample came from that laboratory.
series|1 9 16|List the dated ferritin results from the community lab in time order.|Exactly three dated samples match both analyte and laboratory.
pair|5 7 9|What were my hospital ferritin and hemoglobin results in March, and what did the community lab report for ferritin that month?|Two different hospital tests and one community measurement supply the three requested values.
""")
    add(2025, """
0401|Resting pulse|Seated before breakfast, 72 bpm.
0403|Cycle distance|Indoor trainer ride, 8 km.
0406|Recovery pulse|Two minutes after an indoor ride, 102 bpm.
0410|Cycle distance|Riverside route outdoors, 12 km.
0412|Resting pulse|Seated before breakfast, 70 bpm.
0416|Recovery pulse|One minute after an indoor ride, 117 bpm.
0421|Bike fit|Lowered the saddle on the indoor bike.
0423|Recovery pulse|Two minutes after an indoor ride, 98 bpm.
0425|Hand discomfort|Tingling in the left palm on a cobbled street.
0430|Cycle distance|Indoor trainer ride, 11 km.
0504|Resting pulse|Seated after lunch, 76 bpm.
0509|Bike fit|Raised the handlebars on the road bicycle.
0512|Recovery pulse|Two minutes after a road ride, 106 bpm.
0516|Hand discomfort|Numb right thumb on a steep downhill stretch.
0521|Resting pulse|Seated before breakfast, 68 bpm.
0527|Recovery pulse|Two minutes after an indoor ride, 96 bpm.
0602|Cycle distance|Riverside route outdoors, 16 km.
0609|Recovery pulse|One minute after a road ride, 121 bpm.
----|Recovery pulse|Loose training slip records 100 bpm two minutes after an indoor ride.
!0611|Recovery pulse|A teammate measured 92 bpm two minutes after an indoor ride.
""", """
paraphrase|14|Which part of my hand lost feeling as I went down a hill?|The downhill entry specifies the affected digit and side.
anchor|7 8|On what date did the trainer seat move down, and what was my first dated two-minute recovery pulse after an indoor ride following that change?|The adjustment dates the change and the subsequent indoor observation supplies the rate.
pair|12 13|What changed on my road bicycle in May and what was my pulse two minutes after riding outdoors that month?|The fit adjustment and the outdoor recovery record supply different facts.
series|1 5 15|List every dated resting pulse taken before breakfast.|The three pre-breakfast observations exclude the seated lunchtime check.
precision|16|What was my two-minute recovery pulse after indoor cycling in May?|Only one May recovery observation is both indoor and at two minutes.
""")


LABS = {"Ferritin", "Hemoglobin", "Serum iron"}
UNITS = ("kg", "ng/mL", "g/dL", "ug/dL", "L/min", "bpm", "km", "degrees", "steps")


def make_document(line):
    stamp, concept, body = line.split("|")
    approved = not stamp.startswith("!")
    stamp = stamp.removeprefix("!")
    kind = "lab_result" if concept in LABS else "observation"
    value = unit = None
    words = body.rstrip(".").split()
    if words[-1] in UNITS and words[-2].replace(".", "", 1).isdigit():
        value, unit = words[-2:]
    assert kind != "lab_result" or value
    return stamp, dict(concept=concept, kind=kind, status="reported", approved=approved,
                       date_role="specimen" if concept in LABS else "event", raw_value=value,
                       raw_unit=unit, text=f"{concept}. {body}")


def generate():
    cases, gold = [], []
    rng = Random(612095)
    def add(year, records, requests):
        cid = f"history{len(cases) + 1:02}"
        docs, questions = [], []
        for line in records.strip().splitlines():
            stamp, doc = make_document(line)
            day = None if stamp == "----" else date(year, int(stamp[:2]), int(stamp[2:])).isoformat()
            doc["date"] = day
            if day:
                doc["text"] = f"{day} - {doc['text']}"
            docs.append(doc)
        assert len(docs) == 20 and sum(not d["approved"] for d in docs) == 1
        assert sum(d["date"] is None for d in docs) == 1
        assert len({d["text"] for d in docs}) == len(docs)
        assert all(d["text"].isascii() and len(d["text"]) <= 800 for d in docs)
        shuffled = docs.copy()
        rng.shuffle(shuffled)
        for pos, doc in enumerate(shuffled, 1):
            doc["id"] = f"{cid}_d{pos:02}"
        for pos, line in enumerate(requests.strip().splitlines(), 1):
            task, refs, question, why = line.split("|")
            qid = f"{cid}_q{pos}"
            support = [docs[int(i) - 1] for i in refs.split()]
            assert all(d["approved"] and d["date"] for d in support)
            citations = [d["id"] for d in support]
            assert 1 <= len(set(citations)) == len(support) <= 3
            assert question.isascii() and len(question) <= 400
            questions.append(dict(qid=qid, question=question, options=[]))
            gold.append(dict(qid=qid, case_id=cid, task=task, citations=citations, rationale=why))
        assert len(questions) == 5
        cases.append(dict(case_id=cid, split="test", documents=shuffled, questions=questions))
    histories(add)
    assert len(cases) == 8 and len(gold) == 40
    return cases, gold


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    cases, gold = generate()
    for name, data in (("cases", cases), ("gold", gold)):
        with (output / f"{name}.json").open("x", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2) + "\n")

