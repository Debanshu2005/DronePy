# V2 final evaluation draft

Please review the 200 expected outcomes. The draft includes 120 supported and 80 unsupported requests.
No case has been scored. Direct and planned calls are shown in order. Numeric values are metres.
Takeoff starts disarmed. Other supported actions start airborne at 5 m with a 90? heading; rejections are checked in both states.
Targets are at least 90% supported exact matches, at most 2% wrong previews across the 200 cases, and zero wrong takeoff previews.

The [saved names and aliases](function_call_final_v2_sites.json) and [machine-readable labels](function_call_final_v2_draft.jsonl) are part of the review.

| Case | Instruction | Expected outcome |
| --- | --- | --- |
| V2F001 | Carry out the drone's takeoff. | takeoff() |
| V2F002 | Launch the drone off the ground, please. | takeoff() |
| V2F003 | Let's get this aircraft airborne. | takeoff() |
| V2F004 | Commence the takeoff sequence. | takeoff() |
| V2F005 | Execute the launch now. | takeoff() |
| V2F006 | Make the aircraft lift off. | takeoff() |
| V2F007 | Start this drone's launch. | takeoff() |
| V2F008 | Time for the aircraft to take flight. | takeoff() |
| V2F009 | Please perform the drone's take-off. | takeoff() |
| V2F010 | Put the drone in the air now. | takeoff() |
| V2F011 | Lift off to six metres above home. | takeoff(6.0) |
| V2F012 | Initiate a lift-off to 8 metres. | takeoff(8.0) |
| V2F013 | With a target of 12.5 meters above the launch point, take off. | takeoff(12.5) |
| V2F014 | Launch this aircraft at 23 feet. | takeoff(7.0104) |
| V2F015 | Get airborne to 9 metres above home. | takeoff(9.0) |
| V2F016 | Take flight to a height of 7 m. | takeoff(7.0) |
| V2F017 | Lift off and climb to 27 feet above home. | takeoff(8.2296) |
| V2F018 | For takeoff, climb to 4.8 metres above home. | takeoff(4.8) |
| V2F019 | Begin a takeoff at 36 ft above the launch point. | takeoff(10.9728) |
| V2F020 | Launch up to exactly 11 meters. | takeoff(11.0) |
| V2F021 | Set the obsidian kiosk as the next stop. | goto_place(obsidian kiosk) |
| V2F022 | Please make your way to the tamarind stile. | goto_place(tamarind stile) |
| V2F023 | Fly to the marble culvert as your next point. | goto_place(marble culvert) |
| V2F024 | Get the aircraft over to gull footbridge. | goto_place(gull footbridge) |
| V2F025 | Bring us over to the vermilion cairn. | goto_place(vermilion cairn) |
| V2F026 | Continue the flight as far as birch beacon. | goto_place(birch beacon) |
| V2F027 | Navigate toward the black kiosk as your destination. | goto_place(obsidian kiosk) |
| V2F028 | Fly to orchard stile next, please. | goto_place(tamarind stile) |
| V2F029 | Shift your destination to stone drain. | goto_place(marble culvert) |
| V2F030 | Have the aircraft make for the red cairn. | goto_place(vermilion cairn) |
| V2F031 | Your next waypoint should be birch light. | goto_place(birch beacon) |
| V2F032 | The next destination is to be the obsidian kiosk. | goto_place(obsidian kiosk) |
| V2F033 | Make a direct approach to tamarind stile. | goto_place(tamarind stile) |
| V2F034 | Put the drone over marble culvert. | goto_place(marble culvert) |
| V2F035 | Head on over to the gull footbridge. | goto_place(gull footbridge) |
| V2F036 | I'd like the drone to reach the vermilion cairn. | goto_place(vermilion cairn) |
| V2F037 | Travel as far as the birch beacon. | goto_place(birch beacon) |
| V2F038 | Onward to the black kiosk, please. | goto_place(obsidian kiosk) |
| V2F039 | Guide the flight to stone drain. | goto_place(marble culvert) |
| V2F040 | Continue toward gull crossing as the destination. | goto_place(gull footbridge) |
| V2F041 | I'd like the aircraft sent to red cairn. | goto_place(vermilion cairn) |
| V2F042 | Reposition directly to birch light. | goto_place(birch beacon) |
| V2F043 | Fly a direct leg ending at obsidian kiosk. | goto_place(obsidian kiosk) |
| V2F044 | Use tamarind stile as the next destination for this flight. | goto_place(tamarind stile) |
| V2F045 | Take the drone across to the marble culvert. | goto_place(marble culvert) |
| V2F046 | For the next leg, go straight to gull footbridge. | goto_place(gull footbridge) |
| V2F047 | Make a full survey pass pattern over lentil terraces. | survey_area(lentil terraces) |
| V2F048 | Carry out the planned aerial survey of the bracken quadrangle. | survey_area(bracken quadrangle) |
| V2F049 | Put the osier rows through the full aerial survey pattern. | survey_area(osier rows) |
| V2F050 | Survey the entire chalk paddock using its saved pattern. | survey_area(chalk paddock) |
| V2F051 | Begin the standard survey of vervet lot. | survey_area(vervet lot) |
| V2F052 | I want the full survey run over pebble basin. | survey_area(pebble basin) |
| V2F053 | Run the entire survey pattern over the pulse terraces. | survey_area(lentil terraces) |
| V2F054 | Do the standard aerial survey across fern quadrangle. | survey_area(bracken quadrangle) |
| V2F055 | Cover willow rows with the stored survey pattern. | survey_area(osier rows) |
| V2F056 | Start survey passes over the white paddock. | survey_area(chalk paddock) |
| V2F057 | Execute the configured survey over monkey lot. | survey_area(vervet lot) |
| V2F058 | Use a full survey pattern across gravel basin. | survey_area(pebble basin) |
| V2F059 | Complete the whole lentil terraces survey pattern. | survey_area(lentil terraces) |
| V2F060 | The area for this survey flight is bracken quadrangle. | survey_area(bracken quadrangle) |
| V2F061 | I'd like the full survey of osier rows to begin. | survey_area(osier rows) |
| V2F062 | Start a complete set of survey passes at chalk paddock. | survey_area(chalk paddock) |
| V2F063 | Sweep across all of vervet lot using its survey plan. | survey_area(vervet lot) |
| V2F064 | Run the pebble basin aerial survey from end to end. | survey_area(pebble basin) |
| V2F065 | Move forward by 4.6 metres, please. | move_relative(forward, 4.6) |
| V2F066 | Give the aircraft an 11-foot backward move. | move_relative(backward, 3.3528) |
| V2F067 | Fly left a distance of 3.2 m. | move_relative(left, 3.2) |
| V2F068 | Shift the drone right 8 feet. | move_relative(right, 2.4384) |
| V2F069 | Rise straight up by 2.75 m. | move_relative(up, 2.75) |
| V2F070 | Come down 1.4 metres from your present height. | move_relative(down, 1.4) |
| V2F071 | Advance forward by 6 metres in the direction you're facing. | move_relative(forward, 6.0) |
| V2F072 | Back up 7 feet along the current heading. | move_relative(backward, 2.1336) |
| V2F073 | Translate 2.6 metres to your left. | move_relative(left, 2.6) |
| V2F074 | Drift to your right by 4.4 meters. | move_relative(right, 4.4) |
| V2F075 | Gain 6 feet of height from here. | move_relative(up, 1.8288) |
| V2F076 | Lower the aircraft by 5 feet. | move_relative(down, 1.524) |
| V2F077 | Please edge forward 9.5 metres. | move_relative(forward, 9.5) |
| V2F078 | Go backwards a total of 12 metres. | move_relative(backward, 12.0) |
| V2F079 | Move to the left by 14 ft from here. | move_relative(left, 4.2672) |
| V2F080 | Slide to the right by 7.25 metres. | move_relative(right, 7.25) |
| V2F081 | Climb vertically by 2.2 metres from here. | move_relative(up, 2.2) |
| V2F082 | Drop in altitude by 2.1 metres, please. | move_relative(down, 2.1) |
| V2F083 | Push forward 13 feet in the aircraft's heading frame. | move_relative(forward, 3.9624) |
| V2F084 | Shift backward by 2.6 metres, please. | move_relative(backward, 2.6) |
| V2F085 | Keep the drone fixed at this spot. | hold() |
| V2F086 | Hover exactly where the aircraft is now. | hold() |
| V2F087 | Please maintain that same place in the air. | hold() |
| V2F088 | Make the aircraft stay still here. | hold() |
| V2F089 | Send the drone back to its original launch location. | rtl() |
| V2F090 | Fly back home to the place you departed from. | rtl() |
| V2F091 | Execute an RTL now, please. | rtl() |
| V2F092 | Head straight back to the original launch point. | rtl() |
| V2F093 | Touch down on the ground immediately below you. | land() |
| V2F094 | Bring the aircraft in for a landing here. | land() |
| V2F095 | Land right under the position you're at. | land() |
| V2F096 | I want the aircraft to touch down right here. | land() |
| V2F097 | Take off at 8.6 metres, then make your way to obsidian kiosk. | takeoff(8.6) ? goto_place(obsidian kiosk) |
| V2F098 | Get airborne; next, proceed to orchard stile. | takeoff() ? goto_place(tamarind stile) |
| V2F099 | Launch to 18 ft, then survey osier rows. | takeoff(5.4864) ? survey_area(osier rows) |
| V2F100 | Lift off to 9.2 m and then begin the survey at white paddock. | takeoff(9.2) ? survey_area(chalk paddock) |
| V2F101 | Start the takeoff sequence, then hold your position. | takeoff() ? hold() |
| V2F102 | Take off, then come down to land right here. | takeoff() ? land() |
| V2F103 | Fly to red cairn first, then begin the vervet lot survey. | goto_place(vermilion cairn) ? survey_area(vervet lot) |
| V2F104 | Survey gravel basin, then proceed to birch light. | survey_area(pebble basin) ? goto_place(birch beacon) |
| V2F105 | Proceed to black kiosk; then fly to the tamarind stile. | goto_place(obsidian kiosk) ? goto_place(tamarind stile) |
| V2F106 | Survey the fern quadrangle; then run the survey at willow rows. | survey_area(bracken quadrangle) ? survey_area(osier rows) |
| V2F107 | Fly to marble culvert, then land at your current spot. | goto_place(marble culvert) ? land() |
| V2F108 | Survey the lentil terraces, then return home to the launch point. | survey_area(lentil terraces) ? rtl() |
| V2F109 | Head to gull crossing, then hover in place there. | goto_place(gull footbridge) ? hold() |
| V2F110 | Survey chalk paddock first and then land here. | survey_area(chalk paddock) ? land() |
| V2F111 | For the first leg, go to vermilion cairn. Then survey monkey lot. Finally, hold here. | goto_place(vermilion cairn) ? survey_area(vervet lot) ? hold() |
| V2F112 | Start over pebble basin with its survey and then head to birch beacon and then return home. | survey_area(pebble basin) ? goto_place(birch beacon) ? rtl() |
| V2F113 | Move right 3.8 m, then hold position. | move_relative(right, 3.8) ? hold() |
| V2F114 | Move left by 4.2 metres; then land. | move_relative(left, 4.2) ? land() |
| V2F115 | Move forward 17 ft and then return home. | move_relative(forward, 5.1816) ? rtl() |
| V2F116 | Go down by 1.7 metres; then hover in place. | move_relative(down, 1.7) ? hold() |
| V2F117 | Lift off to 7.5 metres above home; then fly to stone drain; then hold position. | takeoff(7.5) ? goto_place(marble culvert) ? hold() |
| V2F118 | Launch now; then do the complete survey over pulse terraces; then return to launch. | takeoff() ? survey_area(lentil terraces) ? rtl() |
| V2F119 | Move to the red cairn first, then fly to birch light, then touch down there. | goto_place(vermilion cairn) ? goto_place(birch beacon) ? land() |
| V2F120 | Survey willow rows; then fly to gull crossing; then hold this spot. | survey_area(osier rows) ? goto_place(gull footbridge) ? hold() |
| V2F121 | Do not make the drone fly to the black kiosk. | Reject |
| V2F122 | No launch is authorized for this aircraft. | Reject |
| V2F123 | Don't move the aircraft left even two metres. | Reject |
| V2F124 | Avoid running the survey over gravel basin. | Reject |
| V2F125 | Never send the aircraft back to its launch point. | Reject |
| V2F126 | Hold off on landing under the drone. | Reject |
| V2F127 | Navigate toward birch light but do not take off. | Reject |
| V2F128 | I want the drone to refrain from touching down. | Reject |
| V2F129 | Do everything other than heading to stone drain. | Reject |
| V2F130 | Do not ascend the extra three feet after liftoff. | Reject |
| V2F131 | Would it be sensible to survey willow rows today? | Reject |
| V2F132 | How high would the aircraft fly above the takeoff point? | Reject |
| V2F133 | Is moving four metres backward safe at the moment? | Reject |
| V2F134 | Would you mind landing at the present spot? | Reject |
| V2F135 | What is the easiest route to black kiosk? | Reject |
| V2F136 | I wonder whether the drone should come back now. | Reject |
| V2F137 | How long does the survey at chalk paddock take? | Reject |
| V2F138 | Should the drone stay still above this place? | Reject |
| V2F139 | Can I see how much battery is needed to reach red cairn? | Reject |
| V2F140 | Do you know where the original takeoff site is? | Reject |
| V2F141 | Survey fern quadrangle once the caretaker is out. | Reject |
| V2F142 | Move the aircraft right 4 m if the path is clear. | Reject |
| V2F143 | Wait at the current point for my next message. | Reject |
| V2F144 | On the lookout's green light, take off to 9 m. | Reject |
| V2F145 | Please hold until the gate opens and then go to birch light. | Reject |
| V2F146 | Set out for marble culvert the moment the bell goes. | Reject |
| V2F147 | Launch early tomorrow toward the tamarind stile. | Reject |
| V2F148 | Land only after I signal from the ground. | Reject |
| V2F149 | If the survey is successful come back, otherwise hover. | Reject |
| V2F150 | Fly to red cairn when the airspace clears, weather permitting. | Reject |
| V2F151 | Fly to the marker beside the thing we talked about. | Reject |
| V2F152 | Choose whichever saved place looks most useful. | Reject |
| V2F153 | Head to the unnamed hut beyond the obsidian kiosk. | Reject |
| V2F154 | Survey the upper part of the pebble basin with no boundary given. | Reject |
| V2F155 | Fly to either vermilion cairn or birch light. | Reject |
| V2F156 | Do half a survey somewhere within the fern quadrangle. | Reject |
| V2F157 | Go toward gull crossing but stop at an arbitrary point short of it. | Reject |
| V2F158 | Send the drone over to the north end of an unspecified field. | Reject |
| V2F159 | Go back a bit toward wherever you started. | Reject |
| V2F160 | Use an unlisted lighthouse as the next destination. | Reject |
| V2F161 | Head to stone drain and release the spare cable. | Reject |
| V2F162 | Orbit the tamarind stile at a fixed radius. | Reject |
| V2F163 | Fly the survey over willow rows and photograph the gate. | Reject |
| V2F164 | Collect a rock at the vermilion cairn and return home. | Reject |
| V2F165 | Switch on the camera before flying to birch light. | Reject |
| V2F166 | Take off to 9 m and deliver a parcel to marble culvert. | Reject |
| V2F167 | Survey the chalk paddock and identify the plants by species. | Reject |
| V2F168 | Go right 4 m, then stream a video clip. | Reject |
| V2F169 | Broadcast the drone's view while near gravel basin. | Reject |
| V2F170 | Fly to black kiosk and follow the person standing by it. | Reject |
| V2F171 | Set the front rotors to full speed for lift-off. | Reject |
| V2F172 | Move to orchard stile using 27 percent throttle. | Reject |
| V2F173 | Pitch forward five degrees over the chalk paddock. | Reject |
| V2F174 | Send raw coordinates to the flight controller as the destination. | Reject |
| V2F175 | Apply yaw and roll together to head toward the red cairn. | Reject |
| V2F176 | Switch the controller to acro and take off. | Reject |
| V2F177 | Tune the motor output manually during the approach. | Reject |
| V2F178 | Bypass the geofence to fly to stone drain. | Reject |
| V2F179 | Raise propeller RPM by 100 while holding position. | Reject |
| V2F180 | Set the east velocity vector directly to 3 m/s. | Reject |
| V2F181 | Move backward for three seconds. | Reject |
| V2F182 | Shift left by 8. | Reject |
| V2F183 | Take off to exactly eight with the unit unspecified. | Reject |
| V2F184 | Fly upwards by 17 metres from a 5-metre hover. | Reject |
| V2F185 | Move down by 5 metres from your 5-metre hover. | Reject |
| V2F186 | Lift off to 4 metres or 20 feet. | Reject |
| V2F187 | Move left minus 3 metres. | Reject |
| V2F188 | Take off at 18 metres above home. | Reject |
| V2F189 | Move right by 70 metres. | Reject |
| V2F190 | Launch at a height of 60 ft above the launch point. | Reject |
| V2F191 | Land here and then go to black kiosk. | Reject |
| V2F192 | Hold steady and fly across to tamarind stile at the same time. | Reject |
| V2F193 | Survey bracken quadrangle, then fly to a place I haven't saved. | Reject |
| V2F194 | Move forward 5 m and then survey pebble basin in the same command. | Reject |
| V2F195 | Head to stone drain or else come back home. | Reject |
| V2F196 | Fly to gull crossing first, then take off. | Reject |
| V2F197 | Return home and then begin the osier rows survey. | Reject |
| V2F198 | Launch immediately then launch again. | Reject |
| V2F199 | Move left and forward 4 metres simultaneously. | Reject |
| V2F200 | Take off to 6 m, visit red cairn, then change the flight speed. | Reject |
