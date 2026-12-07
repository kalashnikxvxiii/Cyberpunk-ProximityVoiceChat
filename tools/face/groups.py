"""The face controls VoiceChat drives: graph variable -> rig tracks.

Picked by how much they move in the game's own lipsync (tools/face: all 414 tracks of 60 random
sets); left/right pairs move together there. Two kinds:
- poses on the LipsyncPoseOutput layer (jaw, lips, tongue, throat, neck, brows);
- the lipsync controls the game sets alongside them while someone talks: lipSyncEnvelope and
  muzzleLips (how much of the lipsync layer reaches the face), jaliJaw and jaliLips (JALI's jaw and
  lip articulation), lowerFace. Without them the poses alone barely show.
Blinks and eye squints are left out too: the game's idle face already blinks.
"""
S = "LipsyncPoseOutput"


def lpo(*tracks):
    return [t + S for t in tracks]


GROUPS = [
    ("vc_jaw_open", lpo("jaw_mid_open")),
    ("vc_lips_together_up", lpo("lips_together_up")),
    ("vc_lips_together_dn", lpo("lips_together_dn")),
    ("vc_lips_purse", lpo("lips_l_purse", "lips_r_purse")),
    ("vc_lips_funnel", lpo("lips_l_funnel", "lips_r_funnel")),
    ("vc_lips_suck_up", lpo("lips_suck_up")),
    ("vc_lips_suck_dn", lpo("lips_suck_dn")),
    ("vc_lips_puff", lpo("lips_puff_up", "lips_puff_dn")),
    ("vc_lips_corner_up", lpo("lips_l_corner_up", "lips_r_corner_up")),
    ("vc_lips_corner_dn", lpo("lips_l_corner_dn", "lips_r_corner_dn")),
    ("vc_lips_corner_stretch", lpo("lips_l_corner_stretch", "lips_r_corner_stretch")),
    ("vc_lips_stretch", lpo("lips_l_stretch", "lips_r_stretch")),
    ("vc_lips_pull", lpo("lips_l_pull", "lips_r_pull")),
    ("vc_lips_lower_raise", lpo("lips_l_lower_raise", "lips_r_lower_raise")),
    ("vc_lips_upper_raise", lpo("lips_l_upper_raise", "lips_r_upper_raise")),
    ("vc_lips_chin_raise", lpo("lips_chin_raise")),
    ("vc_nose_snear", lpo("nose_l_snear", "nose_r_snear")),
    ("vc_tongue_base_up", lpo("tongue_mid_base_up")),
    ("vc_tongue_base_back", lpo("tongue_mid_base_back")),
    ("vc_tongue_base_fwd", lpo("tongue_mid_base_fwd")),
    ("vc_tongue_lift", lpo("tongue_mid_lift")),
    ("vc_tongue_tip_up", lpo("tongue_mid_tip_up")),
    ("vc_tongue_tip_dn", lpo("tongue_mid_tip_dn")),
    ("vc_throat_open", lpo("neck_throat_open")),
    ("vc_throat_adams_dn", lpo("neck_throat_adamsApple_dn")),
    ("vc_throat_adams_up", lpo("neck_throat_adamsApple_up")),
    ("vc_throat_compress", lpo("neck_throat_compress")),
    ("vc_neck_tighten", lpo("neck_tighten")),
    ("vc_neck_platysma", lpo("neck_l_platysma_flex", "neck_r_platysma_flex")),
    ("vc_neck_stretch", lpo("neck_l_sternocleidomastoid_flex", "neck_r_sternocleidomastoid_flex",
                            "neck_l_stretch", "neck_r_stretch")),
    ("vc_brows_raise", lpo("eye_l_brows_raise_in", "eye_r_brows_raise_in",
                           "eye_l_brows_raise_out", "eye_r_brows_raise_out")),
    ("vc_lipsync_envelope", ["lipSyncEnvelope"]),
    ("vc_muzzle_lips", ["muzzleLips"]),
    ("vc_jali_jaw", ["jaliJaw"]),
    ("vc_jali_lips", ["jaliLips"]),
    ("vc_lower_face", ["lowerFace"]),
]

# The AnimOverrideWeight layer, which the game sets alongside: how much of the face underneath (its
# idle expression: a grin, a cigarette) gives way to the lipsync. Not learned, it follows a rule the
# game's lipsync keeps exactly: each pose's weight is minus the pose, and the expression muscles
# around the mouth give way a further 0.21 x muzzleLips while someone talks.
W = "AnimOverrideWeight"
GIVE_WAY = 0.21
EXPRESSION = {"vc_lips_corner_up", "vc_lips_corner_dn", "vc_lips_corner_stretch", "vc_lips_pull",
              "vc_lips_lower_raise", "vc_lips_upper_raise"}
# (graph variable, tracks, pose variable it mirrors or None, x muzzleLips)
HOLDS = [(var + "_hold", [t[:-len(S)] + W for t in tracks], var, GIVE_WAY if var in EXPRESSION else 0.0)
         for var, tracks in GROUPS if tracks[0].endswith(S) and var != "vc_brows_raise"]
HOLDS.append(("vc_lips_corner_wide_hold", ["lips_l_corner_wide" + W, "lips_r_corner_wide" + W], None, GIVE_WAY))
