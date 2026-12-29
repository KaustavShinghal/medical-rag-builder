"""Independent fictional retrieval corpus. Rebuild with Python 3.12 -B generator.py."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
KINDS = {
    's': ('lab_result', 'specimen'),
    'l': ('lab_result', 'report'),
    'm': ('medication', 'event'),
    'o': ('observation', 'consultation'),
    'v': ('observation', 'event'),
    'c': ('assessment', 'consultation'),
    'p': ('procedure', 'event'),
    'r': ('assessment', 'report'),
    'h': ('observation', 'historical'),
}
TASKS = ('routine', 'multi_topic', 'filtered_sequence', 'before_after', 'paraphrase')
PROFILES = []

def profile(tag, rows, questions):
    PROFILES.append((tag, rows.strip().splitlines(), questions.strip().splitlines()))


profile('orchard', """
b1 2013-10-07 h wrist_pain Recalled an episode of right wrist pain while pruning trees. Settled by winter.
b2 2016-04-23 o seasonal_rhinitis Runny nose returned during blossom week.
b3 2016-06-11 m nasal_spray Started saline nasal spray in the morning.
b4 2017-09-05 o grip_strength Right grip 21 kg and left 25 kg at the hand clinic.
b5 2017-09-13 r wrist_imaging Plain films of right wrist read as normal.
b6 2017-09-28 p wrist_support Therapist issued a rigid right wrist brace for night wear.
b7 2017-10-21 o grip_strength Right grip 23 kg. Pinch still tires quickly.~23~kg
b8 2018-02-10 o hand_function Able to turn the house key again. Still needs someone to open jam jars.
b9 2018-06-04 s platelet_count Platelets 257 x10^9/L on annual panel.~257~x10^9/L
b10 2018-09-16 o wrist_pain New ache on left after a long harvest day.
b11 2018-11-09 p wrist_support Left wrist fitted with a soft wrap for daytime use.
b12 2019-05-25 o seasonal_rhinitis Morning sneezing, especially after mowing.
b13 2019-09-08 o grip_strength Right hand grip measured 19 kg on dynamometer.~19~kg
b14 2019-10-19 p hand_therapy Began supervised putty exercises for the right hand.
b15 2019-11-28 o grip_strength Left hand only today, 24 kg. Right thumb taped.~24~kg
b16 2020-01-07 o grip_strength Grip dynamometer, right side 26 kg.~26~kg
b17 2020-04-30 o hand_function Now opens sealed jars without a helper. Still drops coins.
b18 2020-08-06 s platelet_count Platelet count 271 x10^9/L.~271~x10^9/L
b19 2021-03-14 m nasal_spray Changed from plain saline to fluticasone spray.
b20 2021-04-20 o grip_strength Right grip 28 kg after warm-up.~28~kg
b21 2021-09-11 c wrist_pain Wrist review mentions the 2017 night brace. Pain is now intermittent.
b22 2022-01-26 o hand_function Coins no longer slip from grasp. Trouble tying small knots.
b23 2023-08-15 o grip_strength Left grip 27 kg. Right not tested.~27~kg
b24 2024-06-22 s platelet_count Platelets 268 x10^9/L.~268~x10^9/L
b25 2025-01-09 o grip_strength Right grip reached 29 kg.~29~kg
b26 - o grip_strength Loose therapy card says right grip 30 kg.~30~kg
b27 !2024-03-21 o grip_strength Brother's evaluation records right grip 32 kg.~32~kg
""", """
routine b24 | What was the last platelet count on file? | The final specimen gave 268 x10^9/L.
multi_topic b11 b19 | Which support was fitted on the left, and what replaced the saline spray? | The left support was a soft daytime wrap. Fluticasone replaced saline.
filtered_sequence b13 b16 b20 | List right-hand grip readings in order from January 2019 through December 2021. | Right readings were 19, 26 and 28 kg.
before_after b13 b14 b16 | What were the closest right-hand grip measurements on either side of starting supervised putty work? Include the start date. | The 19 kg reading precedes the start on 2019-10-19. The next right reading is 26 kg.
paraphrase b8 b17 | Find the two entries that show the change from relying on another person to managing a tight kitchen lid alone. | One visit records help with jam jars. The later note establishes independent opening.
""")


profile('chorus', """
k1 2011-02-16 h voice_loss Recalled losing her voice for a weekend after a school concert.
k2 2014-09-30 s TSH Thyroid panel, TSH 2.8 mIU/L.~2.8~mIU/L
k3 2015-06-12 c throat_irritation Throat clearing during choir practice. No loss of range reported.
k4 2015-07-21 p laryngoscopy Flexible scope shows mild swelling on both cords.
k5 2015-07-28 o voice_endurance Can sing for 15 minutes before the tone frays.~15~minutes
k6 2015-08-11 o voice_endurance Speaking voice fades after 40 minutes of reading aloud.~40~minutes
k7 2015-08-23 p voice_therapy First individual speech therapy session for the voice. Practised humming.
k8 2015-09-19 o voice_endurance Singing limit now 22 minutes before audible roughness.~22~minutes
k9 2015-10-02 m antacid Antacid liquid added after the evening meal.
k10 2016-02-07 p laryngoscopy Repeat scope records a tiny nodule on the left vocal fold.
k11 2016-02-14 o voice_endurance Sang for 30 minutes before fatigue.~30~minutes
k12 2016-03-29 o voice_endurance After 50 minutes of conversation she needs a pause.~50~minutes
k13 2016-11-08 s TSH TSH 3.1 mIU/L.~3.1~mIU/L
k14 2017-01-12 o voice_function Soprano line still breaks. Moved down to sing alto with the group.
k15 2017-05-04 m antacid Stopped the evening antacid liquid due to its chalky taste.
k16 2017-07-13 p voice_therapy Group breathing workshop completed.
k17 2018-10-27 p laryngoscopy Scope found smooth edges on both vocal folds.
k18 2019-04-18 s TSH TSH on repeat sample 2.5 mIU/L.~2.5~mIU/L
k19 2019-12-03 o voice_function Back with the sopranos for the holiday programme.
k20 2020-07-16 c throat_irritation Dry throat on video calls. Notes prior nodule in 2016.
k21 2021-01-29 o voice_endurance Singing lasts 38 minutes before strain.~38~minutes
k22 2021-09-02 m lozenges Began using glycerin lozenges on rehearsal days.
k23 2022-11-19 p laryngoscopy Mirror examination limited by gagging. No view of the folds.
k24 2023-02-24 s TSH TSH 2.9 mIU/L.~2.9~mIU/L
k25 - o voice_endurance Vocal diary gives 45 minutes of singing before strain.~45~minutes
k26 !2015-08-15 o voice_endurance Daughter's music camp record lists a 35 minute singing limit.
""", """
routine k15 | Why was the evening antacid discontinued? | She disliked the chalky taste.
multi_topic k10 k13 | During 2016, what did the repeat scope show and what was the thyroid stimulating hormone result? | The left fold had a small nodule. TSH was 3.1 mIU/L.
filtered_sequence k5 k8 k11 | Pull out singing endurance in minutes for 2015 and 2016, earliest first. Exclude speaking tests. | The singing trials gave 15, 22 and 30 minutes.
before_after k5 k7 k8 | When did one-to-one voice therapy begin and how long could she sing just before and next recorded after that visit? | She sang 15 minutes before the first session on 2015-08-23 and 22 minutes afterward.
paraphrase k14 k19 | Which visits document leaving the higher choral part and eventually taking it up again? | She moved from soprano to alto and later rejoined the sopranos.
""")


profile('pedals', """
d1 2012-03-27 h ankle_injury Old history dates a left ankle sprain to a hiking trip.
d2 2013-12-02 s haemoglobin Haemoglobin 14.2 g/dL.~14.2~g/dL
d3 2016-02-13 v ankle_injury Fell from a bicycle at a junction. Unable to stand on the right foot.
d4 2016-02-14 r ankle_radiograph Films of right ankle show a distal fibula fracture.
d5 2016-02-15 p immobilisation Below-knee plaster applied to right leg.
d6 2016-02-18 o mobility Uses two crutches even indoors.
d7 2016-03-03 s haemoglobin Haemoglobin measured 13.8 g/dL.~13.8~g/dL
d8 2016-03-09 r ankle_radiograph Right ankle film shows maintained alignment.
d9 2016-03-25 o mobility Can manage the stairs with a rail and one crutch.
d10 2016-03-28 p immobilisation Removed the plaster and fitted a walking boot.
d11 2016-04-06 o mobility Walking around the flat without crutches. Uses one outside.
d12 2016-04-30 r ankle_radiograph Bridging callus visible on right ankle X-ray.
d13 2016-05-05 p rehabilitation Started pool sessions for right ankle mobility.
d14 2016-05-21 o cycling Five minutes on the stationary bike without discomfort.
d15 2016-07-14 o cycling First bicycle ride round the block outdoors. Stopped once at the hill.
d16 2016-09-29 c ankle_pain Ache on right only after long walks. February fracture reviewed.
d17 2017-03-12 r ankle_radiograph Left ankle film after twisting on gravel shows no fracture.
d18 2017-05-25 o cycling Commuting by bicycle three days each week.
d19 2017-08-03 s haemoglobin Haemoglobin 14.1 g/dL.~14.1~g/dL
d20 2018-06-17 o mobility Uses no walking aid on uneven ground.
d21 2019-10-02 r ankle_radiograph Right ankle X-ray reads healed fracture, joint space preserved.
d22 2020-01-08 s haemoglobin Haemoglobin 13.9 g/dL.~13.9~g/dL
d23 2022-12-11 c ankle_pain Left ankle sore with new winter boots.
d24 2023-02-04 p rehabilitation Balance class for left ankle completed.
d25 - o mobility Stair note, two crutches and close supervision.
d26 !2016-03-30 o mobility Partner's physio sheet reports a single cane for indoor walking.
d27 2024-10-23 s haemoglobin Haemoglobin 14.4 g/dL.~14.4~g/dL
d28 2025-02-02 o cycling Uses a folding bicycle to reach the station most mornings.
""", """
routine d13 | What kind of rehabilitation started in May 2016? | Pool sessions for the right ankle began that month.
multi_topic d3 d4 d7 | What brought on the 2016 injury, which bone was fractured and what was the March haemoglobin? | A cycling fall preceded the distal fibula fracture. March haemoglobin was 13.8 g/dL.
filtered_sequence d4 d8 d12 d21 | Trace the findings on right ankle X-rays from 2016 onward. Leave out the left side. | The four right films describe fracture, alignment, callus and healing in order.
before_after d6 d9 d10 d11 | Date the switch from plaster to a boot. Describe walking aids at the two mobility reviews just before the switch and the first one after it. | Two crutches indoors and then a rail with one crutch on stairs were recorded before 2016-03-28. At the next mobility check a crutch was only used outdoors.
paraphrase d15 | Which entry first puts the rider back on the road under their own pedal power after the break? | Riding around the block was outdoors.
""")


profile('dawn', """
f1 2012-10-21 h shift_work Old roster confirms rotating shifts began in the autumn.
f2 2015-04-16 o sleep_pattern Wakes at noon after night duty. Estimates four hours of sleep.
f3 2015-06-28 s ferritin Ferritin 43 ng/mL.~43~ng/mL
f4 2016-01-20 c sleepiness Nodded off on the bus home twice this month.
f5 2016-03-11 r sleep_study Home recording reports 18 respiratory events per hour.
f6 2016-04-02 p PAP_setup Issued positive airway pressure device with a nasal mask.
f7 2016-04-29 o PAP_use Device download, average nightly use 3.2 hours.~3.2~hours
f8 2016-05-10 o mouth_dryness Dry mouth wakes him twice most nights.
f9 2016-05-26 p PAP_setup Added a heated humidifier to the bedside unit.
f10 2016-06-12 o mouth_dryness Mouth still dry on waking but no longer interrupts sleep.
f11 2016-06-30 o PAP_use Download shows 4.6 hours per night on average.~4.6~hours
f12 2016-09-09 o PAP_use Estimates wearing the mask six hours each night. No card available.
f13 2016-10-20 s ferritin Ferritin repeat 47 ng/mL.~47~ng/mL
f14 2017-01-14 p PAP_setup Replaced nasal mask with a full-face model because of leak.
f15 2017-03-03 o PAP_use Downloaded nightly mean 5.1 hours.~5.1~hours
f16 2017-11-23 o mouth_dryness No more morning dryness. Water tank runs empty by breakfast.
f17 2018-02-18 v shift_work Accepted a fixed daytime rota. Last overnight duty ended this morning.
f18 2018-04-05 o sleep_pattern Sleeps from eleven at night until six on work days.
f19 2018-12-08 o PAP_use Machine report, nightly average 5.8 hours.~5.8~hours
f20 2019-03-22 s ferritin Ferritin 51 ng/mL.~51~ng/mL
f21 2019-07-06 c sleepiness Still sleepy on long train rides. Discussed original home study.
f22 2020-09-18 p PAP_setup New seal fitted to the full-face mask.
f23 2021-05-04 r sleep_study Repeat laboratory study records 12 respiratory events per hour.
f24 2022-07-29 o PAP_use Device download, average nightly use 6.4 hours.~6.4~hours
f25 2024-11-02 o shift_work Still on daytime duty. Occasionally takes Saturday mornings.
f26 !2016-06-02 o mouth_dryness Roommate reports severe dry mouth on treatment in his own clinic note.
f27 - o PAP_use Printed download with no visit stamp, 7.1 hours average.~7.1~hours
""", """
routine f5 | How many breathing events per hour appeared in the home study? | The home recording gave 18 per hour.
multi_topic f13 f14 | Pair the last ferritin result in 2016 with the reason for the mask change early the following year. | Ferritin was 47 ng/mL. Leak prompted a change to a full-face mask.
filtered_sequence f7 f11 f15 | For 2016 and 2017, chart the device-recorded average hours of nightly use. Ignore the personal estimates. | The three machine means were 3.2, 4.6 and 5.1 hours.
before_after f8 f9 f10 | When was the heated water attachment added and what was happening to sleep due to oral dryness immediately before and after? | On either side of humidifier fitting on 2016-05-26, dryness changed from waking him twice to no interruptions.
paraphrase f17 | Find the record where working through the small hours stopped being part of his regular job. | His final night duty ended as he moved to a fixed daytime schedule.
""")


profile('flour', """
g1 2013-08-02 o hand_rash Red dry patches over knuckles after washing trays.
g2 2013-08-08 m emollient Started plain petrolatum after work.
g3 2014-01-17 o hand_rash Skin clear during a fortnight away from the bakery.
g4 2014-02-12 o hand_rash Cracks returned four shifts after going back.
g5 2014-03-27 p patch_testing Patch series applied to upper back.
g6 2014-03-29 r patch_testing First reading, weak reaction to fragrance mix. Nickel negative.
g7 2014-03-31 r patch_testing Final patch reading, fragrance mix positive and nickel still negative.
g8 2014-04-19 v hand_wash Switched the bakery sink to an unscented cleanser.
g9 2014-05-21 o hand_rash Itch eased. Cracks persist on both thumbs.
g10 2015-09-06 s vitamin_D Serum vitamin D 19 ng/mL.~19~ng/mL
g11 2015-10-14 m emollient Changed to a urea hand cream. Grease from the ointment marked the bags.
g12 2016-03-15 o glove_use Powdered latex gloves still in use for dough handling.
g13 2016-05-03 s vitamin_D Serum vitamin D 26 ng/mL.~26~ng/mL
g14 2016-09-21 o hand_rash Six open splits counted on the fingertips.
g15 2016-10-08 v glove_use Replaced latex gloves at work with powder-free nitrile.
g16 2016-10-30 o hand_rash Two fingertip splits remain. Palms clear.
g17 2017-01-11 o glove_use Wears cotton liners for the evening cleanup.
g18 2017-03-18 o hand_rash No open fissures seen at review.
g19 2017-09-17 s vitamin_D Serum vitamin D 31 ng/mL.~31~ng/mL
g20 2019-02-04 h hand_rash Retrospective diary dates a brief flare to the week the ovens were replaced.
g21 2020-04-25 c hand_rash New redness across wrists. Revisited the old fragrance test.
g22 2021-05-16 m emollient Started a ceramide lotion for the wrists.
g23 2023-08-22 s vitamin_D Serum vitamin D 28 ng/mL.~28~ng/mL
g24 2024-02-13 r patch_testing Repeat series read as negative for rubber additives.
g25 2025-06-27 o glove_use Uses reusable rubber gloves for dishwashing at home.
g26 !2016-10-14 o hand_rash Cousin's dermatology letter notes five fingertip cracks.
g27 - s vitamin_D Vitamin D 37 ng/mL on an unlabelled specimen slip.~37~ng/mL
""", """
routine g7 | What was the final 2014 patch reading for nickel and fragrance mix? | Nickel stayed negative. Fragrance mix was positive at the final read.
multi_topic g8 g11 | Which change was made at the bakery sink and why was the greasy ointment later replaced? | The cleanser became unscented. Grease was marking the bags.
filtered_sequence g10 g13 g19 | Give the dated vitamin D series up to the end of 2017, with units. | Samples measured 19, 26 and 31 ng/mL.
before_after g14 g15 g16 | Identify the date of the nitrile switch and compare the nearest recorded counts of fingertip splits before and after it. | Six splits were counted before 2016-10-08 and two after.
paraphrase g3 g4 | Where is the evidence that time off the job coincided with clearing and that the trouble came back on returning? | The entry from time away records clear skin and the return entry records cracks four shifts later.
""")


profile('radio', """
t1 2010-10-25 h hearing_history Reports years of machinery noise until retirement from surveying on this date.
t2 2012-05-04 o hearing_function Needs the television very loud. Doorbell usually heard.
t3 2012-06-19 r audiometry Right ear word recognition in quiet 84 percent.~84~percent
t4 2012-06-21 r audiometry Left ear word recognition in quiet 92 percent.~92~percent
t5 2012-07-06 p hearing_aid Right behind-the-ear aid fitted with a standard dome.
t6 2012-08-09 o hearing_function Television volume down. Struggles in the crowded lunch hall.
t7 2013-11-12 p wax_removal Wax removed by suction on the right.
t8 2014-04-24 r audiometry Right ear word recognition 76 percent with background noise.~76~percent
t9 2014-05-01 r audiometry Right ear, words in quiet 82 percent.~82~percent
t10 2014-12-28 o hearing_aid Whistle when wearing a wool hat over the right aid. Batteries last five days.
t11 2015-03-09 p hearing_aid Changed right dome to a custom mould.
t12 2015-03-22 o hearing_aid No feedback with hat on. Batteries last four days.
t13 2016-07-17 p wax_removal Irrigated left ear only.
t14 2016-08-02 r audiometry Left ear word score in quiet 78 percent.~78~percent
t15 2016-09-29 p hearing_aid First left aid fitted, rechargeable model.
t16 2017-01-04 o hearing_function Can follow bridge partners across the table. Still misses auction calls.
t17 2017-03-13 r audiometry Right ear word score in quiet 74 percent.~74~percent
t18 2018-06-11 c tinnitus Ringing on left at bedtime. Recalls prior noise exposure.
t19 2019-02-20 o hearing_function Now hears the kettle whistle from the next room.
t20 2019-09-07 p hearing_aid Right aid replaced with rechargeable unit after battery door cracked.
t21 2020-08-13 r audiometry In quiet, left ear word recognition 80 percent.~80~percent
t22 2021-11-05 p wax_removal Both ear canals cleared with microsuction.
t23 2022-03-15 r audiometry Right word recognition in quiet 70 percent.~70~percent
t24 2023-05-06 c tinnitus Ringing now noticed in both ears after long radio sessions.
t25 2024-12-08 o hearing_function Phone conversations easier with direct audio streaming.
t26 - r audiometry Right words in quiet 62 percent on a loose audiogram.~62~percent
t27 !2017-10-17 r audiometry Spouse's right word test in quiet scored 96 percent.~96~percent
""", """
routine t20 | Why did the right hearing aid need replacing in 2019? | The battery door had cracked.
multi_topic t13 t15 | For 2016, which ear was irrigated and what type of aid was later fitted for the first time on that side? | The left ear was irrigated and later received a rechargeable aid.
filtered_sequence t3 t9 t17 t23 | Put all dated right ear speech recognition percentages measured in quiet in chronological order. | The right scores without competing noise were 84, 82, 74 and 70 percent.
before_after t14 t15 t21 | Bracket the first left aid fitting with the preceding and next available left word scores in quiet. Give all three dates. | The left scores were 78 percent on 2016-08-02 and 80 percent on 2020-08-13, around the fitting on 2016-09-29.
paraphrase t10 t11 t12 | Which three notes trace a squeal under winter headwear, the earpiece alteration and the first check that the sound was gone? | The right aid whistled under a wool hat, the dome became a custom mould and the next check reported no feedback with the hat.
""")


profile('reels', """
n1 2011-12-09 h vision_history An old receipt puts the first pair of reading glasses in this month.
n2 2014-04-15 o eye_pressure Left eye pressure 17 mmHg before dilation.~17~mmHg
n3 2014-05-06 o eye_pressure Right eye pressure 16 mmHg before dilation.~16~mmHg
n4 2015-11-11 o night_vision Halos around headlights. Avoids driving on unlit roads.
n5 2016-01-07 c lens_review Early lens haze described on both sides, greater on the left.
n6 2016-01-18 m eye_drops Began lubricating drops at bedtime.
n7 2016-07-18 o eye_pressure Left eye pressure 19 mmHg before dilation.~19~mmHg
n8 2017-06-27 o eye_pressure Left eye pressure after dilation 22 mmHg.~22~mmHg
n9 2017-11-16 o visual_acuity Best corrected left distance vision 6/18.
n10 2018-01-23 p lens_surgery Left cataract extracted with a monofocal implant.
n11 2018-01-24 o eye_pressure Left pressure before dilation 18 mmHg.~18~mmHg
n12 2018-02-19 o visual_acuity Corrected distance acuity left 6/9.
n13 2018-03-02 o night_vision Started driving to the cinema after dark again.
n14 2018-08-05 o visual_acuity Best corrected right distance vision 6/12.
n15 2019-04-14 p lens_surgery Right cataract extraction with a toric lens.
n16 2019-05-22 o visual_acuity Corrected right distance acuity 6/6.
n17 2019-07-03 o eye_pressure Right pressure before dilation 15 mmHg.~15~mmHg
n18 2020-09-28 m eye_drops Changed to preservative-free tears after stinging.
n19 2021-03-13 c dry_eyes Grit on waking, worse after the fan runs overnight.
n20 2021-10-06 o eye_pressure Left pressure before dilation 16 mmHg.~16~mmHg
n21 2022-08-31 o visual_acuity Left distance acuity with correction 6/12.
n22 2022-09-21 c lens_review Clouding of left posterior capsule. Left implant from 2018 in position.
n23 2022-10-03 p capsulotomy Laser capsulotomy completed on the left.
n24 2022-12-12 o visual_acuity Left distance acuity with glasses 6/6.
n25 2024-02-04 o eye_pressure Left pressure before dilation 17 mmHg.~17~mmHg
n26 2025-09-12 o night_vision Occasional glare when it rains. Still drives in town.
n27 !2018-02-02 o visual_acuity Sister's chart records corrected left vision 6/24.
n28 - o eye_pressure Left pressure 21 mmHg before dilation, visit date missing.~21~mmHg
""", """
routine n18 | What prompted the move to preservative-free tears? | The change followed stinging.
multi_topic n10 n15 n23 | Match each cataract operation to the implant type and identify the eye treated with laser later. | The left implant was monofocal and the right was toric. Laser treatment was on the left.
filtered_sequence n2 n7 n11 n20 | Collect left-sided pressure readings taken before pupil dilation through 2021, in date order. | The relevant pressures were 17, 19, 18 and 16 mmHg.
before_after n9 n10 n12 n21 | Date the left cataract extraction. Give the last corrected distance acuity on that side before surgery and the first two readings on that side afterward. | The left measurement was 6/18 before surgery on 2018-01-23. The next two left readings were 6/9 and 6/12.
paraphrase n4 n13 | Which entries show a restriction on getting around by car after dark and a later return to evening trips? | The driver avoided unlit roads and later drove to the cinema after dark again.
""")


profile('coast', """
s1 2012-07-23 h stone_history Patient dates passage of a small stone at home to a summer holiday.
s2 2015-07-12 v flank_pain Left loin pain while travelling by coach. Trip cut short.
s3 2015-07-13 r renal_imaging CT describes a 5 mm stone in the left lower ureter.~5~mm
s4 2015-07-15 s creatinine Serum creatinine 1.1 mg/dL.~1.1~mg/dL
s5 2015-07-19 p ureteroscopy Left ureteric stone retrieved with basket. Temporary stent placed.
s6 2015-07-24 l stone_analysis Laboratory identifies calcium oxalate as the main component.
s7 2015-07-29 p stent_removal Temporary left stent removed in clinic.
s8 2015-08-24 r renal_imaging Ultrasound shows no remaining left-sided stone.
s9 2015-10-28 s urine_volume Complete 24-hour collection, urine volume 1.35 L.~1.35~L
s10 2016-04-15 s urine_volume Overnight 12-hour collection yielded 0.72 L.~0.72~L
s11 2016-06-02 o fluid_intake Drinks from a 500 mL bottle at the desk. Often forgets to refill.
s12 2016-09-07 s urine_volume Full day urine collection, 24 hours, volume 1.48 L.~1.48~L
s13 2016-12-19 s creatinine Serum creatinine 0.9 mg/dL.~0.9~mg/dL
s14 2017-03-03 v fluid_intake Enabled hourly phone reminders to refill the water bottle.
s15 2017-04-20 s urine_volume Complete 24-hour urine volume 2.06 L.~2.06~L
s16 2017-08-06 o fluid_intake Leaves phone on silent during meetings and misses refill alerts. Keeps a jug at work instead.
s17 2018-03-01 r renal_imaging Ultrasound reports a 3 mm right renal calculus.~3~mm
s18 2018-03-07 s urine_volume Reported volume 1.1 L for planned 24-hour urine. Missed two voids.~1.1~L
s19 2018-04-08 s urine_volume Repeat 24-hour urine complete, volume 2.21 L.~2.21~L
s20 2018-11-16 c flank_pain Brief right-sided ache after gardening. Reviewed prior left stone removal.
s21 2019-07-10 s creatinine Serum creatinine 1.0 mg/dL.~1.0~mg/dL
s22 2020-01-23 r renal_imaging Ultrasound shows unchanged 3 mm right kidney stone.~3~mm
s23 2021-05-14 s urine_volume Complete 24-hour collection, volume 1.94 L.~1.94~L
s24 2022-10-05 v flank_pain Right-sided colic on a coastal walk.
s25 2022-10-08 l stone_analysis Passed fragment reported as predominantly uric acid.
s26 2023-06-22 s creatinine Serum creatinine 0.8 mg/dL.~0.8~mg/dL
s27 2025-03-12 r renal_imaging Ultrasound found no calculus in either kidney.
s28 !2017-04-02 s urine_volume Father's completed 24-hour urine collection totalled 1.92 L.~1.92~L
s29 - s urine_volume Complete 24-hour volume 2.51 L on detached sheet.~2.51~L
""", """
routine s7 | On which date did the temporary stent come out? | Clinic removal took place on 2015-07-29.
multi_topic s3 s5 s6 | For the 2015 episode, locate the stone on CT, name the retrieval method and give the main material on analysis. | The lower left ureteric stone was removed with a basket. The main constituent was calcium oxalate.
filtered_sequence s9 s12 s15 s19 | List only complete 24-hour urine volumes from 2015 through 2018 in order, skipping partial samples. | Complete totals were 1.35, 1.48, 2.06 and 2.21 L.
before_after s13 s14 s21 | What serum creatinine values and dates fall closest on either side of activating the refill alerts? Date the alert change too. | The 0.9 mg/dL result on 2016-12-19 precedes 2017-03-03. Next was 1.0 mg/dL on 2019-07-10.
paraphrase s16 | Find the account of how keeping water within reach at the office took over when the electronic prompts could not be heard. | The phone was silent in meetings and a jug was kept at work instead.
""")


profile('quiet', """
y1 2010-11-14 h headache_history Recalled the first severe headache during a school debate.
y2 2014-02-28 c headache_pattern Pain behind right eye after long days at a screen. No diary yet.
y3 2014-07-07 o eye_check Distance vision normal with glasses.
y4 2015-02-18 m pain_relief Began using ibuprofen for attacks.
y5 2015-06-03 o headache_days Paper log for May, 8 headache days.~8~headache days
y6 2015-08-09 o headache_days Estimates 10 days of pain in July from memory. Diary lost.
y7 2015-12-05 o headache_days November journal tallies 11 headache days.~11~headache days
y8 2016-01-22 o work_absence Missed three full shifts because of head pain in the last month.
y9 2016-02-01 v screen_setup Moved the workstation away from the window to cut reflections.
y10 2016-02-28 o work_absence One full shift lost to headache since the last review.
y11 2016-03-04 o headache_days February log, 7 headache days.~7~headache days
y12 2016-06-16 m pain_relief Stopped ibuprofen because of stomach discomfort.
y13 2016-07-05 o headache_days June diary shows four attacks across 6 headache days.~6~headache days
y14 2016-10-29 c headache_pattern Zigzag lights about twenty minutes before pain, first described today.
y15 2017-01-03 o headache_days December 2016 diary records 5 headache days.~5~headache days
y16 2017-03-19 p eye_check Eye examination after flashes. Retinas flat.
y17 2018-03-01 v screen_setup Fitted a matte filter to the monitor at home.
y18 2018-05-03 o headache_days April journal shows 4 headache days.~4~headache days
y19 2018-09-24 o work_absence Worked from home on two painful days. No shifts missed.
y20 2019-07-13 c headache_pattern Light sensitivity even between attacks. Reviewed the earlier zigzags.
y21 2020-04-11 o headache_days App summary for March, 9 headache days.~9~headache days
y22 2021-09-12 v screen_setup Returned to the office and fitted a second monitor.
y23 2022-01-06 o headache_days December diary, 3 headache days.~3~headache days
y24 2023-02-25 o work_absence Took one half day off after head pain on the train.
y25 2024-12-04 c headache_pattern Now mostly bilateral temple pressure without warning lights.
y26 !2016-03-01 o headache_days Housemate's February log lists 12 headache days.~12~headache days
y27 - o headache_days Diary fragment gives 2 headache days. Month and year missing.~2~headache days
""", """
routine y12 | What reason is given for stopping ibuprofen? | Stomach discomfort was reported.
multi_topic y14 y16 | What visual symptom was first recorded in October 2016 and what did the next eye examination report about the retinas? | Zigzags preceded pain and the later exam reported flat retinas.
filtered_sequence y5 y7 y11 y13 | In records dated in 2015 or 2016, give the headache-day counts from written logs only. Sort by visit date and exclude attack counts. | The documented counts are 8, 11, 7 and 6 days.
before_after y8 y9 y10 | When was the desk moved away from the window? Compare the full shifts lost to head pain at the immediately preceding and following absence reviews. | Three shifts were reported before the move on 2016-02-01 and one at the next review. The reporting periods differ.
paraphrase y19 | Which visit describes keeping up with the job remotely despite two symptomatic days? | The patient worked from home on both painful days.
""")


profile('pear', """
j1 2011-07-17 h dental_history Remembers a sports injury that chipped an upper front tooth.
j2 2013-03-19 c jaw_pain Right jaw aches in the morning. Partner hears grinding at night.
j3 2013-03-26 p dental_imaging Panoramic film taken. No impacted molar seen.
j4 2013-04-02 o jaw_opening Unassisted opening 31 mm between incisors.~31~mm
j5 2013-04-23 p dental_appliance Soft upper night guard delivered.
j6 2013-05-31 o jaw_opening Unassisted jaw opening 34 mm.~34~mm
j7 2013-10-11 o dental_appliance Soft guard torn beside the back tooth.
j8 2013-11-02 p dental_appliance Fitted a hard acrylic lower splint as a replacement.
j9 2014-01-06 o jaw_opening Assisted maximum 42 mm using gentle pressure.~42~mm
j10 2014-04-14 o jaw_opening Active jaw opening without help 37 mm.~37~mm
j11 2014-09-08 c jaw_pain Left click, painless. Right morning ache less frequent.
j12 2015-02-12 o eating Can eat sliced fruit but has to cut up sandwiches.
j13 2015-02-17 p jaw_therapy Attended first jaw stretching class.
j14 2015-03-02 o eating Managed a sandwich whole. Avoiding nuts.
j15 2015-04-20 o jaw_opening Unassisted gap between incisors 39 mm.~39~mm
j16 2016-08-16 p dental_restoration Repaired the old front tooth chip with composite.
j17 2017-03-30 o dental_appliance Lower splint pinches the gum near the canine.
j18 2017-04-04 p dental_appliance Polished the edge of the lower splint by the canine.
j19 2018-08-23 o jaw_opening Assisted opening 44 mm.~44~mm
j20 2019-02-11 o jaw_opening Unassisted opening 40 mm.~40~mm
j21 2020-05-06 c jaw_pain Right-sided discomfort during a long telephone call. Past grinding reviewed.
j22 2021-09-07 p dental_imaging Bitewing films show a small cavity at the upper right premolar.
j23 2021-10-16 p dental_restoration Upper right premolar restored with composite.
j24 2023-04-21 o eating Crunches almonds again. No trouble at meals.
j25 2025-05-02 o jaw_opening Active opening without assistance 38 mm.~38~mm
j26 - o jaw_opening Undated dental chart, unassisted opening 36 mm.~36~mm
j27 !2015-02-23 o eating Son's feeding review says he still cuts sandwiches into quarters.
""", """
routine j11 | Which side had a painless click in 2014? | The painless click was on the left.
multi_topic j1 j16 | What date does the history give for the front tooth chip, how did it happen and what material later repaired it? | The recalled sports injury dates to 2011-07-17 and the repair used composite.
filtered_sequence j4 j6 j10 j15 | Trace unaided jaw opening in millimetres at visits through 2015. Exclude measurements taken with help. | The four active gaps were 31, 34, 37 and 39 mm.
before_after j12 j13 j14 | Date the first stretching class and use the nearest food notes on each side of it to describe how sandwiches were handled. | Cutting was required before the class on 2015-02-17. A whole sandwich was manageable after it.
paraphrase j5 j7 j8 | Which records show the original overnight mouthpiece, what went wrong with it and the different replacement? | A soft upper guard was issued, tore beside a back tooth and was replaced with a hard lower splint.
""")


profile('lantern', """
w1 2010-06-18 h reflux_history Dates the first episode of burning after a meal to a long train journey.
w2 2012-03-16 o sleep_position Sleeps flat with one thin pillow.
w3 2012-04-09 c reflux_symptoms Burning behind breastbone in the evening. Sour taste on waking.
w4 2012-07-12 m acid_relief Chewable antacid taken as needed after dinner.
w5 2012-08-13 s haemoglobin Haemoglobin 12.7 g/dL.~12.7~g/dL
w6 2013-01-16 o meal_diary Late supper of vegetable curry followed by burning at midnight.
w7 2013-02-28 o meal_diary Burning at midday after strong coffee with lunch.
w8 2013-03-07 o meal_diary Late supper of plain rice, comfortable all night.
w9 2013-04-15 o meal_diary After a late supper of tomato pasta, woke with burning twice.
w10 2013-05-20 p upper_endoscopy Upper endoscopy completed under sedation. Small hiatus hernia described.
w11 2013-05-24 r biopsy Gastric tissue report describes mild chronic inflammation.
w12 2013-07-02 m acid_relief Began a morning course of omeprazole.
w13 2013-08-03 o meal_diary Late supper, cheese toast. Burning woke her just after one.
w14 2013-09-17 c reflux_symptoms Reports burning on three nights in the past week. No trouble swallowing.
w15 2013-10-01 v sleep_position Carpenter raised the head end of the bed on blocks.
w16 2013-10-23 c reflux_symptoms One night with burning in the last week. Morning taste unchanged.
w17 2014-01-14 o meal_diary Early supper of bean stew followed by burning before bed.
w18 2014-02-18 o meal_diary Ate a late supper of lentil soup and slept without burning.
w19 2014-06-27 m acid_relief Morning capsule discontinued. Uses an alginate liquid occasionally.
w20 2014-11-12 o meal_diary Late supper of fried noodles followed by burning at three in the morning.
w21 2015-04-21 s haemoglobin Haemoglobin 13.4 g/dL.~13.4~g/dL
w22 2015-10-06 o sleep_position Blocks removed after a house move. Uses a foam wedge now.
w23 2016-02-28 o meal_diary Burning after a late supper of fried bread.
w24 2016-05-14 c reflux_symptoms Sour taste absent this month. Still clearing throat at breakfast.
w25 2017-07-25 o meal_diary No discomfort after reheated rice at lunch.
w26 2017-12-07 p upper_endoscopy Repeat upper scope, hernia again noted. No biopsy taken.
w27 2018-03-22 o sleep_position Wedge slips overnight. Back to two pillows.
w28 2018-05-16 c swallowing Food sticks briefly with dry bread. Liquids pass easily.
w29 2018-06-13 r swallow_study Contrast swallow report describes normal passage into the stomach.
w30 2019-09-29 s haemoglobin Haemoglobin 13.1 g/dL.~13.1~g/dL
w31 2020-04-05 c swallowing Can eat toast again without pausing for water.
w32 2021-02-07 m acid_relief Restarted omeprazole for a limited course.
w33 2022-09-20 c reflux_symptoms Reviewed old gastroscopy findings. Burning now rare.
w34 2024-01-26 o meal_diary New diary records burning after late pizza at a party.
w35 2025-04-12 s haemoglobin Haemoglobin 13.0 g/dL.~13.0~g/dL
w36 !2014-10-03 o meal_diary Flatmate's log records burning after a late supper of pickles and cheese.
w37 - o meal_diary Burning after late supper of onion fritters. Entry has no date.
""", """
routine w11 | What did the gastric tissue report describe? | The tissue report described mild chronic inflammation.
multi_topic w28 w29 w31 | In the swallowing history, which food first stuck, what did the contrast test show and what could she later eat without stopping for water? | Dry bread stuck, contrast passed normally, and she later managed toast without water breaks.
filtered_sequence w6 w9 w13 w20 | From the 2013 and 2014 diary, list in order only late suppers followed by burning. What was eaten on each occasion? | Vegetable curry, tomato pasta, cheese toast and fried noodles meet both conditions.
before_after w14 w15 w16 | Find the nearest symptom reports before and after raising the head of the bed. Give the date of that alteration and both counts of nights with burning. | The reports went from three nights to one around the installation on 2013-10-01.
paraphrase w22 w27 | How did moving house change what propped her up in bed and what happened when the replacement would not stay put? | Blocks gave way to a foam wedge. When it slipped she went back to pillows.
""")


profile('signal', """
z1 2011-09-21 h palpitation_history First recalls a racing heartbeat during a long ferry crossing.
z2 2013-08-07 o pulse Seated clinic pulse 78 bpm.~78~bpm
z3 2014-01-14 c palpitations Rapid flutter twice this month after rushing for the train.
z4 2014-01-15 p ECG Resting tracing recorded sinus rhythm at 76 bpm.~76~bpm
z5 2014-01-20 s potassium Potassium 4.2 mmol/L.~4.2~mmol/L
z6 2014-02-03 p ambulatory_monitor Fitted a 24-hour wired recorder with adhesive pads.
z7 2014-02-10 r ambulatory_monitor Holter report, rare atrial premature beats. No symptom button presses.
z8 2014-04-02 o caffeine Four cups of black tea before noon on most days.
z9 2015-06-19 o pulse Home pulse during a spell 112 bpm.~112~bpm
z10 2015-09-07 s potassium Potassium 4.0 mmol/L.~4.0~mmol/L
z11 2016-04-21 o episode_log Diary, pounding while hanging laundry. Stopped in two minutes.
z12 2016-05-04 o episode_log Diary, pounding at rest while reading the newspaper.
z13 2016-08-08 p ambulatory_monitor Applied seven-day patch to chest.
z14 2016-08-09 o skin_reaction Red rectangle developing around the patch. Itches at the edges.
z15 2016-08-11 p ambulatory_monitor Patch removed ahead of schedule because of skin irritation.
z16 2016-08-18 r ambulatory_monitor Patch report describes isolated ventricular premature beats.
z17 2016-11-12 o episode_log Diary, pounding while carrying a basket up the stairs.
z18 2017-01-15 o pulse Seated clinic pulse 84 bpm.~84~bpm
z19 2017-03-06 v caffeine Swapped all regular tea for a decaffeinated blend at home and work.
z20 2017-05-24 o pulse Watch showed 94 bpm during a walk.~94~bpm
z21 2017-07-08 o pulse Clinic pulse 72 bpm while seated.~72~bpm
z22 2017-12-11 o caffeine One regular tea on Sundays. Weekdays still decaf.
z23 2018-06-17 o episode_log Diary, brief flutter while seated in a theatre.
z24 2018-07-19 s potassium Potassium 4.5 mmol/L.~4.5~mmol/L
z25 2018-07-20 p ECG Resting ECG described as sinus rhythm with a single extra beat.
z26 2018-09-03 p ambulatory_monitor Lent a handheld event recorder with finger contacts. No sticky pads needed.
z27 2018-09-08 o episode_log Diary, missed recording the flutter because the device was at home.
z28 2018-10-15 r ambulatory_monitor Event recorder review, sinus tachycardia on two submitted strips.
z29 2019-01-17 o pulse Seated clinic pulse 75 bpm.~75~bpm
z30 2020-03-22 c palpitations Reports only one spell this winter. Reviewed the earlier patch reaction.
z31 2020-07-02 s potassium Potassium 4.1 mmol/L.~4.1~mmol/L
z32 2021-11-09 o caffeine Drinking regular tea most mornings again.
z33 2022-09-02 p ambulatory_monitor Placed a 48-hour recorder with sensitive-skin electrodes.
z34 2022-09-12 r ambulatory_monitor Two-day tracing recorded short runs of atrial tachycardia.
z35 2023-03-25 o pulse Seated clinic pulse 80 bpm.~80~bpm
z36 2025-10-05 c palpitations Notices a forceful heartbeat during steep climbs.
z37 !2017-03-10 o pulse Uncle's seated clinic pulse 88 bpm.~88~bpm
z38 - r ambulatory_monitor Detached summary of a Holter recording, sinus rhythm throughout.
""", """
routine z10 | What potassium value was recorded in September 2015? | The September specimen measured 4.0 mmol/L.
multi_topic z13 z14 z15 z16 | For the 2016 patch, give the intended wear time, describe the shape of the skin change, date the early removal and state the rhythm finding. | The intended seven days were cut short on 2016-08-11 after rectangular redness developed. The report describes isolated ventricular premature beats.
filtered_sequence z7 z16 z28 | In date order, what findings came from each portable rhythm monitor report before 2020? Omit resting ECGs and fitting notes. | The reports give rare atrial premature beats, isolated ventricular premature beats and sinus tachycardia.
before_after z18 z19 z21 | Compare the seated clinic pulse immediately before and next after the complete change to decaf. Include the date of the change. | The pulse was 84 bpm before 2017-03-06 and 72 bpm after.
paraphrase z26 z27 | Which device worked by touch without attaching anything to the chest, and why did a spell go unrecorded a few days later? | The handheld recorder used finger contacts and had been left at home.
""")



# Internal audit predicates are separate from the hand-selected source keys.
# Three lists of unique facts, then a windowed series and a reference / neighbour rule.
# All patterns match source text, including the date, without consulting source IDs.
CHECKS = {
    'orchard': (
        ['2024-.+Platelets'],
        ['Left wrist fitted', 'Changed from plain saline'],
        ['open jam jars', 'opens sealed jars'],
        (2019, 2021, 'grip strength', r'right', r'Left hand only'),
        ('Began supervised putty', 'grip strength', r'right', r'Left hand only|Right not tested'),
    ),
    'chorus': (
        ['chalky taste'],
        ['2016-.+scope records', '2016-.+TSH'],
        ['moved down to sing alto', 'Back with the sopranos'],
        (2015, 2016, 'voice endurance', r'\bsing|Sang for', ''),
        ('First individual speech', 'voice endurance', r'\bsing|Sang for', ''),
    ),
    'pedals': (
        ['pool sessions'],
        ['Fell from a bicycle', 'distal fibula', '2016-03-.+Haemoglobin'],
        ['bicycle ride round the block'],
        (2016, 2025, 'ankle radiograph', 'right', ''),
        ('Removed the plaster', 'mobility', '.', ''),
    ),
    'dawn': (
        ['Home recording reports'],
        ['2016-.+ferritin', 'because of leak'],
        ['Last overnight duty'],
        (2016, 2017, 'PAP use', r'download', ''),
        ('Added a heated humidifier', 'mouth dryness', '.', ''),
    ),
    'flour': (
        ['2014-.+Final patch reading'],
        ['unscented cleanser', 'marked the bags'],
        ['fortnight away', 'four shifts'],
        (2010, 2017, 'vitamin D', '.', ''),
        ('Replaced latex', 'hand rash', 'fingertip|no open fissures', ''),
    ),
    'radio': (
        ['battery door cracked'],
        ['Irrigated left', 'First left aid'],
        ['Whistle when wearing', 'custom mould', 'No feedback'],
        (2010, 2025, 'audiometry', r'Right.+quiet', ''),
        ('First left aid', 'audiometry', r'Left.*quiet|quiet.*left', ''),
    ),
    'reels': (
        ['after stinging'],
        ['monofocal', 'toric lens', 'Laser capsulotomy'],
        ['unlit roads', 'cinema after dark'],
        (2010, 2021, 'eye pressure', 'Left.*before dilation', ''),
        ('Left cataract extracted', 'visual acuity', 'left', ''),
    ),
    'coast': (
        ['stent removed'],
        ['CT describes', 'retrieved with basket', 'calcium oxalate'],
        ['silent during meetings'],
        (2015, 2018, 'urine volume', r'24.hour', 'Missed'),
        ('Enabled hourly', 'creatinine', 'Serum', ''),
    ),
    'quiet': (
        ['Stopped ibuprofen'],
        ['Zigzag lights', 'Retinas flat'],
        ['Worked from home'],
        (2015, 2016, 'headache days', r'log|journal|diary', 'lost'),
        ('Moved the workstation', 'work absence', 'shift', ''),
    ),
    'pear': (
        ['painless'],
        ['sports injury', 'front tooth chip'],
        ['Soft upper night guard', 'guard torn', 'hard acrylic'],
        (2010, 2015, 'jaw opening', r'Unassisted|without help', ''),
        ('first jaw stretching', 'eating', 'sandwich', ''),
    ),
    'lantern': (
        ['gastric tissue'],
        ['dry bread', 'Contrast swallow', 'without pausing'],
        ['Blocks removed', 'Wedge slips'],
        (2013, 2014, 'meal diary', 'late supper.*burning', 'without burning'),
        ('raised the head end', 'reflux symptoms', 'past week|last week', ''),
    ),
    'signal': (
        ['2015-09-.+Potassium'],
        ['seven-day patch', 'Red rectangle', 'removed ahead', 'Patch report describes'],
        ['finger contacts', 'device was at home'],
        (2010, 2019, 'ambulatory monitor', 'Holter report|Patch report|Event recorder review', ''),
        ('Swapped all regular tea', 'pulse', r'clinic.*seated|seated.*clinic', ''),
    ),
}


def check_answers(tag, records, labels):
    # Exclude undated extracts and other-person records before any positive matches.
    eligible = {k: d for k, d in records.items() if d['approved'] and d['date']}

    def unique(pattern):
        hits = [k for k, d in eligible.items() if re.search(pattern, d['text'], re.I)]
        assert len(hits) == 1, (tag, pattern, hits)
        return hits[0]

    def series(concept, include, exclude):
        hits = [k for k, d in eligible.items() if
                d['concept'] == concept and re.search(include, d['text'], re.I)
                and not (exclude and re.search(exclude, d['text'], re.I))]
        return sorted(hits, key=lambda k: eligible[k]['date'])

    lookup, combined, paraphrase, window, around = CHECKS[tag]
    for task, rules in [('routine', lookup), ('multi_topic', combined), ('paraphrase', paraphrase)]:
        matches = [unique(p) for p in rules]
        assert labels[task] == matches, (tag, task, matches)
    start, end, *criteria = window
    matches = [k for k in series(*criteria) if start <= int(eligible[k]['date'][:4]) <= end]
    assert labels['filtered_sequence'] == matches, (tag, 'sequence', matches)
    anchor = unique(around[0])
    events = series(*around[1:])
    before = [k for k in events if eligible[k]['date'] < eligible[anchor]['date']]
    after = [k for k in events if eligible[k]['date'] > eligible[anchor]['date']]
    n_prior = 2 if tag == 'pedals' else 1
    n_next = 2 if tag == 'reels' else 1
    assert len(before) >= n_prior and len(after) >= n_next, (tag, 'missing neighbours')
    expected = before[-n_prior:] + [anchor] + after[:n_next]
    assert labels['before_after'] == expected, (tag, 'neighbours', events)
    if tag == 'orchard':
        assert labels['routine'] == series('platelet count', '.', '')[-1:]
    if tag == 'dawn':
        results = series('ferritin', '.', '')
        assert labels['multi_topic'][0] == max((k for k in results if eligible[k]['date'].startswith('2016')),
                                              key=lambda k: eligible[k]['date'])


def identifier(namespace, tag, key):
    # Opaque identifiers, independent of source dates, question wording and answer membership.
    raw = ('chestnut.31|' + namespace + '|' + tag + '|' + key).encode('ascii')
    return sha256(raw).hexdigest()[:16]


def document(tag, row):
    key, stamp, role, concept, body = row.split(' ', 4)
    approved = not stamp.startswith('!')
    stamp = stamp.lstrip('!')
    stamp = None if stamp == '-' else stamp
    if stamp is not None:
        calendar = date.fromisoformat(stamp)
        assert 2010 <= calendar.year <= 2025 and calendar.isoformat() == stamp
    kind, date_role = KINDS[role]
    excerpt, *pair = body.split('~')
    assert len(pair) in (0, 2)
    value, unit = pair or (None, None)
    if value is not None:
        assert value and unit and f'{value} {unit}' in excerpt
    text = (stamp or 'Undated') + ' | ' + excerpt
    assert 0 < len(text) <= 450 and text.isascii() and text.isprintable()
    assert not re.search(r'://|www\.|https?', text, re.I)
    assert re.findall(r'\d{4}-\d{2}-\d{2}', text) == ([stamp] if stamp else [])
    return key, dict(id=identifier('record', tag, key), text=text, concept=concept.replace('_', ' '),
                     kind=kind, status='documented', date=stamp, date_role=date_role,
                     raw_value=value, raw_unit=unit, approved=approved)


def build():
    cases, gold = [], []
    assert len(PROFILES) == len(CHECKS) >= 10
    assert {tag for tag, _, _ in PROFILES} == set(CHECKS)
    for tag, rows, questions in PROFILES:
        case_id = identifier('case', tag, '')
        records = dict(document(tag, row) for row in rows)
        docs = sorted(records.values(), key=lambda d: d['id'])
        assert len(rows) == len(docs) and 24 <= len(rows) <= 40
        assert len({d['text'] for d in docs}) == len(docs)
        assert sum(not d['approved'] for d in docs) == 1
        assert sum(d['date'] is None for d in docs) == 1
        assert all(d['date'] or d['approved'] for d in docs)
        assert any(d['date_role'] == 'historical' for d in docs)
        dates = [d['date'] for d in docs if d['date']]
        assert len(set(dates)) == len(dates)
        assert int(max(dates)[:4]) - int(min(dates)[:4]) >= 5
        assert dates != sorted(dates)
        assert max(sum(other['concept'] == d['concept'] for other in docs) for d in docs) >= 4
        items, labels = [], {}
        for i, line in enumerate(questions):
            spec, question, rationale = line.split(' | ')
            task, *keys = spec.split()
            assert task not in labels and task in TASKS
            labels[task] = keys
            assert 1 <= len(keys) <= 4 and len(set(keys)) == len(keys)
            assert all(records[k]['approved'] and records[k]['date'] for k in keys)
            assert question and rationale and line.isprintable() and line.isascii()
            qid = identifier('prompt', tag, str(i))
            items.append(dict(qid=qid, question=question, options=[]))
            gold.append(dict(case_id=case_id, qid=qid, task=task,
                             citations=[records[k]['id'] for k in keys], rationale=rationale))
        assert set(labels) == set(TASKS)
        check_answers(tag, records, labels)
        cases.append(dict(case_id=case_id, split='test', documents=docs,
                          questions=sorted(items, key=lambda q: q['qid'])))
    ids = [c['case_id'] for c in cases] + [d['id'] for c in cases for d in c['documents']]
    ids.extend(q['qid'] for c in cases for q in c['questions'])
    assert len(ids) == len(set(ids)) and all(v.isalnum() for v in ids)
    prompts = [q['question'] for c in cases for q in c['questions']]
    assert len(set(prompts)) == len(prompts)
    assert not any(v in q for v in ids for q in prompts)
    return sorted(cases, key=lambda c: c['case_id']), sorted(gold, key=lambda g: g['qid'])


def output_bytes():
    return {name: (json.dumps(data, indent=2, ensure_ascii=True) + '\n').encode('ascii')
            for name, data in zip(('cases.json', 'gold.json'), build(), strict=True)}


def main():
    import sys
    if not __debug__:
        raise RuntimeError('Verification requires normal Python assertions.')
    assert sys.argv[1:] in ([], ['--verify'])
    verify = sys.argv[1:] == ['--verify']
    files = output_bytes()
    assert files == output_bytes()
    for name, data in files.items():
        path = ROOT / name
        if not verify:
            path.write_bytes(data)
        assert path.read_bytes() == data
    files.update({name: (ROOT / name).read_bytes() for name in ['design.md', 'generator.py']})
    manifest = ''.join(sha256(files[name]).hexdigest() + '  ' + name + '\n'
                       for name in sorted(files)).encode('ascii')
    checksums = ROOT / 'SHA256SUMS.txt'
    if not verify:
        checksums.write_bytes(manifest)
    assert checksums.read_bytes() == manifest
    cases = json.loads(files['cases.json'])
    gold = json.loads(files['gold.json'])
    docs = [d for c in cases for d in c['documents']]
    print(len(cases), 'profiles,', len(docs), 'documents,', len(gold), 'questions,',
          sum(len(g['citations']) for g in gold), 'citations, max length', max(len(d['text']) for d in docs))
    print('Size distribution', {i: sum(len(g['citations']) == i for g in gold) for i in range(1, 5)})
    print('Verified' if verify else 'Generated')


if __name__ == '__main__':
    main()
