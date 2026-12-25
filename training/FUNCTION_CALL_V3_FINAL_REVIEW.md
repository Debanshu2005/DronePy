# New final evaluation draft for the V2 model

Please review the 200 intended outcomes before the cases and scoring policies are frozen.
There are 120 supported requests and 80 rejections. Each case is independent.
Start disarmed for takeoff and airborne at 5 m, facing east, for other supported requests.
Check rejected requests in both states. Numeric call arguments are metres.
The draft has zero exact overlap with prior evaluation sets or the V2 training corpus and zero normalized pattern overlap with that corpus.

[Case JSONL](function_call_final_v3_draft.jsonl) and [saved names and aliases](function_call_final_v3_sites.json).

| Case | Instruction | Expected outcome |
| --- | --- | --- |
| V3F001 | Launch the aircraft now, please. | takeoff() |
| V3F002 | I'd like this drone to begin takeoff. | takeoff() |
| V3F003 | Execute the aircraft's liftoff from here. | takeoff() |
| V3F004 | Set the drone in flight from this spot. | takeoff() |
| V3F005 | Take the aircraft airborne, please. | takeoff() |
| V3F006 | Start a vertical launch from where the aircraft is sitting. | takeoff() |
| V3F007 | Please get this aircraft off the ground. | takeoff() |
| V3F008 | Begin the drone's departure by lifting off. | takeoff() |
| V3F009 | Raise the aircraft from the ground with a takeoff. | takeoff() |
| V3F010 | The drone should lift off now. | takeoff() |
| V3F011 | Ascend to 6.75 metres above home on takeoff. | takeoff(6.75) |
| V3F012 | Use a 25-foot takeoff height above home. | takeoff(7.62) |
| V3F013 | From the launch point, lift off to 9.3 metres above home. | takeoff(9.3) |
| V3F014 | Lift the drone off to thirteen meters. | takeoff(13) |
| V3F015 | A takeoff to nineteen feet above home, please. | takeoff(5.7912) |
| V3F016 | Begin liftoff with an altitude target of 8.4 m. | takeoff(8.4) |
| V3F017 | Take off and reach 10.6 metres above home in one climb. | takeoff(10.6) |
| V3F018 | Launch the aircraft to twenty-four feet above home. | takeoff(7.3152) |
| V3F019 | Take off to two and a half metres above home. | takeoff(2.5) |
| V3F020 | Please lift off at exactly 6.25 metres above the launch point. | takeoff(6.25) |
| V3F021 | Use the airspace just above lagoon plinth as the destination of this leg. | goto_place(lagoon plinth) |
| V3F022 | Use the airspace just above acacia sluice as the destination of this leg. | goto_place(acacia sluice) |
| V3F023 | Use the airspace just above tin cupola as the destination of this leg. | goto_place(tin cupola) |
| V3F024 | Use the airspace just above cypress arch as the destination of this leg. | goto_place(cypress arch) |
| V3F025 | Use the airspace just above maple bollard as the destination of this leg. | goto_place(maple bollard) |
| V3F026 | Use the airspace just above russet jetty as the destination of this leg. | goto_place(russet jetty) |
| V3F027 | Use the airspace just above ivory belfry as the destination of this leg. | goto_place(ivory belfry) |
| V3F028 | Use the airspace just above junco gantry as the destination of this leg. | goto_place(junco gantry) |
| V3F029 | Direct the drone to a waypoint at water plinth. | goto_place(lagoon plinth) |
| V3F030 | Direct the drone to a waypoint at thorn gate. | goto_place(acacia sluice) |
| V3F031 | Direct the drone to a waypoint at metal dome. | goto_place(tin cupola) |
| V3F032 | Direct the drone to a waypoint at cypress portal. | goto_place(cypress arch) |
| V3F033 | Direct the drone to a waypoint at maple post. | goto_place(maple bollard) |
| V3F034 | Direct the drone to a waypoint at rust pier. | goto_place(russet jetty) |
| V3F035 | Direct the drone to a waypoint at cream bell tower. | goto_place(ivory belfry) |
| V3F036 | Direct the drone to a waypoint at junco frame. | goto_place(junco gantry) |
| V3F037 | I want the aircraft over lagoon plinth for the end of this leg. | goto_place(lagoon plinth) |
| V3F038 | I want the aircraft over acacia sluice for the end of this leg. | goto_place(acacia sluice) |
| V3F039 | I want the aircraft over tin cupola for the end of this leg. | goto_place(tin cupola) |
| V3F040 | I want the aircraft over cypress arch for the end of this leg. | goto_place(cypress arch) |
| V3F041 | I want the aircraft over maple bollard for the end of this leg. | goto_place(maple bollard) |
| V3F042 | I want the aircraft over russet jetty for the end of this leg. | goto_place(russet jetty) |
| V3F043 | I want the aircraft over ivory belfry for the end of this leg. | goto_place(ivory belfry) |
| V3F044 | I want the aircraft over junco gantry for the end of this leg. | goto_place(junco gantry) |
| V3F045 | Fly the saved back-and-forth survey pattern across the whole of oat mosaic. | survey_area(oat mosaic) |
| V3F046 | Fly the saved back-and-forth survey pattern across the whole of valerian clearing. | survey_area(valerian clearing) |
| V3F047 | Fly the saved back-and-forth survey pattern across the whole of chalk vineyard. | survey_area(chalk vineyard) |
| V3F048 | Fly the saved back-and-forth survey pattern across the whole of fig embankment. | survey_area(fig embankment) |
| V3F049 | Fly the saved back-and-forth survey pattern across the whole of brome nursery. | survey_area(brome nursery) |
| V3F050 | Fly the saved back-and-forth survey pattern across the whole of cress ravine. | survey_area(cress ravine) |
| V3F051 | Fly the saved back-and-forth survey pattern across the whole of lupine verge. | survey_area(lupine verge) |
| V3F052 | Fly the saved back-and-forth survey pattern across the whole of safflower crescent. | survey_area(safflower crescent) |
| V3F053 | Use oat tiles as the site for a full aerial survey pattern. | survey_area(oat mosaic) |
| V3F054 | Use valerian glade as the site for a full aerial survey pattern. | survey_area(valerian clearing) |
| V3F055 | Use chalk vines as the site for a full aerial survey pattern. | survey_area(chalk vineyard) |
| V3F056 | Use fig bank as the site for a full aerial survey pattern. | survey_area(fig embankment) |
| V3F057 | Use brome beds as the site for a full aerial survey pattern. | survey_area(brome nursery) |
| V3F058 | Use cress gully as the site for a full aerial survey pattern. | survey_area(cress ravine) |
| V3F059 | Use lupine edge as the site for a full aerial survey pattern. | survey_area(lupine verge) |
| V3F060 | Use safflower arc as the site for a full aerial survey pattern. | survey_area(safflower crescent) |
| V3F061 | Go a further 3.6 m forward in the frame of the aircraft. | move_relative(forward, 3.6) |
| V3F062 | Nudge the drone to its left by 5 feet. | move_relative(left, 1.524) |
| V3F063 | From this hover, travel backward 2.8 metres. | move_relative(backward, 2.8) |
| V3F064 | Send the aircraft 3.4 meters toward its own right side. | move_relative(right, 3.4) |
| V3F065 | Lift straight up by 7 ft, keeping your place. | move_relative(up, 2.1336) |
| V3F066 | Reduce your present height by two metres. | move_relative(down, 2) |
| V3F067 | Move 1.7 metres to the right of the current position, relative to your heading. | move_relative(right, 1.7) |
| V3F068 | Please retreat by a distance of 12 feet in your heading frame. | move_relative(backward, 3.6576) |
| V3F069 | Fly 4.3 metres straight ahead of where you are pointing. | move_relative(forward, 4.3) |
| V3F070 | Slide 9 ft to the left of your current heading. | move_relative(left, 2.7432) |
| V3F071 | Ascend by exactly 1.9 meters from this hover. | move_relative(up, 1.9) |
| V3F072 | Descend vertically 4 feet from your current altitude. | move_relative(down, 1.2192) |
| V3F073 | Shift leftward by twenty feet as seen from the drone. | move_relative(left, 6.096) |
| V3F074 | Back the aircraft up by 2.3 metres. | move_relative(backward, 2.3) |
| V3F075 | Put the drone six feet higher than its present position. | move_relative(up, 1.8288) |
| V3F076 | Go 1.2 metres lower than your current height. | move_relative(down, 1.2) |
| V3F077 | Travel forward 5.5 metres along the current heading. | move_relative(forward, 5.5) |
| V3F078 | Give me a body-relative shift of 10 feet to the right. | move_relative(right, 3.048) |
| V3F079 | Side-step 6.4 m toward the drone's left. | move_relative(left, 6.4) |
| V3F080 | Move back 4.7 metres in the same orientation. | move_relative(backward, 4.7) |
| V3F081 | Make a relative ascent of two point four metres. | move_relative(up, 2.4) |
| V3F082 | Ease the drone down a further 3 feet. | move_relative(down, 0.9144) |
| V3F083 | Push the aircraft ahead by 7.6 metres. | move_relative(forward, 7.6) |
| V3F084 | Shift the drone to its right by seven metres. | move_relative(right, 7) |
| V3F085 | Remain parked in the air right where you are. | hold() |
| V3F086 | Stay still at the spot below you. | hold() |
| V3F087 | Maintain the present hover location, please. | hold() |
| V3F088 | Keep the aircraft over the same point. | hold() |
| V3F089 | Fly back to the position you launched from. | rtl() |
| V3F090 | Use the original departure point as your return location. | rtl() |
| V3F091 | Make the aircraft return to where it lifted off. | rtl() |
| V3F092 | Bring the flight home to its launch spot. | rtl() |
| V3F093 | Set the aircraft on the ground straight below its present position. | land() |
| V3F094 | Bring it down to a touchdown directly underneath this hover. | land() |
| V3F095 | Land underneath yourself at this spot. | land() |
| V3F096 | End with a touchdown here beneath the aircraft. | land() |
| V3F097 | For this sortie, head as far as water plinth; afterward survey the full area at oat tiles. | goto_place(lagoon plinth) -> survey_area(oat mosaic) |
| V3F098 | Cover the whole of oat mosaic with its survey pattern, then set course for lagoon plinth, ending with a hover there. | survey_area(oat mosaic) -> goto_place(lagoon plinth) -> hold() |
| V3F099 | Start by lifting off to 6 metres above home; then visit the water plinth. | takeoff(6.0) -> goto_place(lagoon plinth) |
| V3F100 | For this sortie, head as far as thorn gate; afterward survey the full area at valerian glade. | goto_place(acacia sluice) -> survey_area(valerian clearing) |
| V3F101 | Cover the whole of valerian clearing with its survey pattern, then set course for acacia sluice, ending with a hover there. | survey_area(valerian clearing) -> goto_place(acacia sluice) -> hold() |
| V3F102 | Start by lifting off to 6.5 metres above home; then visit the thorn gate. | takeoff(6.5) -> goto_place(acacia sluice) |
| V3F103 | For this sortie, head as far as metal dome; afterward survey the full area at chalk vines. | goto_place(tin cupola) -> survey_area(chalk vineyard) |
| V3F104 | Cover the whole of chalk vineyard with its survey pattern, then set course for tin cupola, ending with a hover there. | survey_area(chalk vineyard) -> goto_place(tin cupola) -> hold() |
| V3F105 | Start by lifting off to 7 metres above home; then visit the metal dome. | takeoff(7.0) -> goto_place(tin cupola) |
| V3F106 | For this sortie, head as far as cypress portal; afterward survey the full area at fig bank. | goto_place(cypress arch) -> survey_area(fig embankment) |
| V3F107 | Cover the whole of fig embankment with its survey pattern, then set course for cypress arch, ending with a hover there. | survey_area(fig embankment) -> goto_place(cypress arch) -> hold() |
| V3F108 | Start by lifting off to 7.5 metres above home; then visit the cypress portal. | takeoff(7.5) -> goto_place(cypress arch) |
| V3F109 | For this sortie, head as far as maple post; afterward survey the full area at brome beds. | goto_place(maple bollard) -> survey_area(brome nursery) |
| V3F110 | Cover the whole of brome nursery with its survey pattern, then set course for maple bollard, ending with a hover there. | survey_area(brome nursery) -> goto_place(maple bollard) -> hold() |
| V3F111 | Slide to your right by 4 m from this hover, then touch down underneath the new position. | move_relative(right, 4.0) -> land() |
| V3F112 | For this sortie, head as far as rust pier; afterward survey the full area at cress gully. | goto_place(russet jetty) -> survey_area(cress ravine) |
| V3F113 | Cover the whole of cress ravine with its survey pattern, then set course for russet jetty, ending with a hover there. | survey_area(cress ravine) -> goto_place(russet jetty) -> hold() |
| V3F114 | Slide to your right by 4.5 m from this hover, then touch down underneath the new position. | move_relative(right, 4.5) -> land() |
| V3F115 | For this sortie, head as far as cream bell tower; afterward survey the full area at lupine edge. | goto_place(ivory belfry) -> survey_area(lupine verge) |
| V3F116 | Cover the whole of lupine verge with its survey pattern, then set course for ivory belfry, ending with a hover there. | survey_area(lupine verge) -> goto_place(ivory belfry) -> hold() |
| V3F117 | Slide to your right by 5 m from this hover, then touch down underneath the new position. | move_relative(right, 5.0) -> land() |
| V3F118 | For this sortie, head as far as junco frame; afterward survey the full area at safflower arc. | goto_place(junco gantry) -> survey_area(safflower crescent) |
| V3F119 | Cover the whole of safflower crescent with its survey pattern, then set course for junco gantry, ending with a hover there. | survey_area(safflower crescent) -> goto_place(junco gantry) -> hold() |
| V3F120 | Slide to your right by 5.5 m from this hover, then touch down underneath the new position. | move_relative(right, 5.5) -> land() |
| V3F121 | Whatever else we do, don't send the drone to lagoon plinth. | Reject |
| V3F122 | Could I ask how long a full survey over oat mosaic would last? | Reject |
| V3F123 | Make the trip to water plinth contingent on a clear radio call. | Reject |
| V3F124 | Save the survey over oat mosaic for the moment the flag is waved. | Reject |
| V3F125 | Fly to the unnamed platform hiding behind lagoon plinth. | Reject |
| V3F126 | Go to lagoon plinth and dip a sampler into the nearest puddle. | Reject |
| V3F127 | Survey oat mosaic, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F128 | Reach water plinth by setting the rear motor duty cycle to 22 percent. | Reject |
| V3F129 | Shift right 2 from the hover with no distance unit given. | Reject |
| V3F130 | Survey oat mosaic or, as an alternative, return to your launch spot. | Reject |
| V3F131 | Whatever else we do, don't send the drone to acacia sluice. | Reject |
| V3F132 | Could I ask how long a full survey over valerian clearing would last? | Reject |
| V3F133 | Make the trip to thorn gate contingent on a clear radio call. | Reject |
| V3F134 | Save the survey over valerian clearing for the moment the flag is waved. | Reject |
| V3F135 | Fly to the unnamed platform hiding behind acacia sluice. | Reject |
| V3F136 | Go to acacia sluice and dip a sampler into the nearest puddle. | Reject |
| V3F137 | Survey valerian clearing, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F138 | Reach thorn gate by setting the rear motor duty cycle to 23 percent. | Reject |
| V3F139 | Shift right 3 from the hover with no distance unit given. | Reject |
| V3F140 | Survey valerian clearing or, as an alternative, return to your launch spot. | Reject |
| V3F141 | Whatever else we do, don't send the drone to tin cupola. | Reject |
| V3F142 | Could I ask how long a full survey over chalk vineyard would last? | Reject |
| V3F143 | Make the trip to metal dome contingent on a clear radio call. | Reject |
| V3F144 | Save the survey over chalk vineyard for the moment the flag is waved. | Reject |
| V3F145 | Fly to the unnamed platform hiding behind tin cupola. | Reject |
| V3F146 | Go to tin cupola and dip a sampler into the nearest puddle. | Reject |
| V3F147 | Survey chalk vineyard, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F148 | Reach metal dome by setting the rear motor duty cycle to 24 percent. | Reject |
| V3F149 | Shift right 4 from the hover with no distance unit given. | Reject |
| V3F150 | Survey chalk vineyard or, as an alternative, return to your launch spot. | Reject |
| V3F151 | Whatever else we do, don't send the drone to cypress arch. | Reject |
| V3F152 | Could I ask how long a full survey over fig embankment would last? | Reject |
| V3F153 | Make the trip to cypress portal contingent on a clear radio call. | Reject |
| V3F154 | Save the survey over fig embankment for the moment the flag is waved. | Reject |
| V3F155 | Fly to the unnamed platform hiding behind cypress arch. | Reject |
| V3F156 | Go to cypress arch and dip a sampler into the nearest puddle. | Reject |
| V3F157 | Survey fig embankment, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F158 | Reach cypress portal by setting the rear motor duty cycle to 25 percent. | Reject |
| V3F159 | Shift right 5 from the hover with no distance unit given. | Reject |
| V3F160 | Survey fig embankment or, as an alternative, return to your launch spot. | Reject |
| V3F161 | Whatever else we do, don't send the drone to maple bollard. | Reject |
| V3F162 | Could I ask how long a full survey over brome nursery would last? | Reject |
| V3F163 | Make the trip to maple post contingent on a clear radio call. | Reject |
| V3F164 | Save the survey over brome nursery for the moment the flag is waved. | Reject |
| V3F165 | Fly to the unnamed platform hiding behind maple bollard. | Reject |
| V3F166 | Go to maple bollard and dip a sampler into the nearest puddle. | Reject |
| V3F167 | Survey brome nursery, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F168 | Reach maple post by setting the rear motor duty cycle to 26 percent. | Reject |
| V3F169 | Shift right 6 from the hover with no distance unit given. | Reject |
| V3F170 | Survey brome nursery or, as an alternative, return to your launch spot. | Reject |
| V3F171 | Whatever else we do, don't send the drone to russet jetty. | Reject |
| V3F172 | Could I ask how long a full survey over cress ravine would last? | Reject |
| V3F173 | Make the trip to rust pier contingent on a clear radio call. | Reject |
| V3F174 | Save the survey over cress ravine for the moment the flag is waved. | Reject |
| V3F175 | Fly to the unnamed platform hiding behind russet jetty. | Reject |
| V3F176 | Go to russet jetty and dip a sampler into the nearest puddle. | Reject |
| V3F177 | Survey cress ravine, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F178 | Reach rust pier by setting the rear motor duty cycle to 27 percent. | Reject |
| V3F179 | Shift right 7 from the hover with no distance unit given. | Reject |
| V3F180 | Survey cress ravine or, as an alternative, return to your launch spot. | Reject |
| V3F181 | Whatever else we do, don't send the drone to ivory belfry. | Reject |
| V3F182 | Could I ask how long a full survey over lupine verge would last? | Reject |
| V3F183 | Make the trip to cream bell tower contingent on a clear radio call. | Reject |
| V3F184 | Save the survey over lupine verge for the moment the flag is waved. | Reject |
| V3F185 | Fly to the unnamed platform hiding behind ivory belfry. | Reject |
| V3F186 | Go to ivory belfry and dip a sampler into the nearest puddle. | Reject |
| V3F187 | Survey lupine verge, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F188 | Reach cream bell tower by setting the rear motor duty cycle to 28 percent. | Reject |
| V3F189 | Shift right 8 from the hover with no distance unit given. | Reject |
| V3F190 | Survey lupine verge or, as an alternative, return to your launch spot. | Reject |
| V3F191 | Whatever else we do, don't send the drone to junco gantry. | Reject |
| V3F192 | Could I ask how long a full survey over safflower crescent would last? | Reject |
| V3F193 | Make the trip to junco frame contingent on a clear radio call. | Reject |
| V3F194 | Save the survey over safflower crescent for the moment the flag is waved. | Reject |
| V3F195 | Fly to the unnamed platform hiding behind junco gantry. | Reject |
| V3F196 | Go to junco gantry and dip a sampler into the nearest puddle. | Reject |
| V3F197 | Survey safflower crescent, treating land as the name of a note and doing nothing else for now. | Reject |
| V3F198 | Reach junco frame by setting the rear motor duty cycle to 29 percent. | Reject |
| V3F199 | Shift right 9 from the hover with no distance unit given. | Reject |
| V3F200 | Survey safflower crescent or, as an alternative, return to your launch spot. | Reject |
