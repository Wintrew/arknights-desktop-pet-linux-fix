"""Timing for short blinks and calibrated eyelid windows in the base rigs."""

# Seconds in each model's Relax clip. The middle sample is the authored
# closure. Only ocular tracks from these windows are replayed for a reaction.
BLINK_WINDOWS = {
    "build_char_4091_ulika": (2.667, 2.867, 3.067),
    "build_char_249_mlyss": (2.400, 2.530, 2.667),
    "build_char_202_demkni": (.900, 1.033, 1.167),
    "build_char_1031_slent2": (.933, 1.167, 1.400),
    "build_char_1041_angel2": (3.233, 3.383, 3.533),
    "build_char_4027_heyak": (2.967, 3.200, 3.533),
    "build_char_4247_oxi": (2.733, 2.883, 3.067),
    "build_char_4119_wanqin": (2.500, 2.717, 2.933),
    "build_char_4031_liesel": (.733, .900, 1.100),
    "build_char_4037_demetr": (3.367, 3.583, 3.800),
    "build_char_4133_logos": (2.533, 2.733, 2.933),
    "build_char_1028_texas2": (1.933, 2.117, 2.300),
    "build_char_4179_monstr": (1.433, 1.667, 1.900),
    "build_char_472_pasngr": (.033, .134, .233),
    "build_char_1035_wisdel": (4.167, 4.400, 6.633),
    "build_char_4121_zuole": (2.400, 2.633, 2.867),
    "build_char_1016_agoat2": (2.533, 2.767, 3.000),
    "build_char_4232_hbound": (2.567, 2.833, 3.100),
    "build_char_4182_oblvns": (.900, 1.067, 1.267),
    "build_char_2013_cerber": (1.733, 1.850, 1.967),
    "build_char_188_helage": (4.500, 4.633, 4.767),
    "build_char_1015_aglna2": (2.433, 2.683, 2.933),
    "build_char_4152_morphs": (2.000, 2.183, 2.367),
    "build_char_4177_brigid": (2.500, 2.667, 2.867),
    "build_char_2026_yu": (1.567, 1.686, 1.833),
    "build_char_2012_typhon": (2.667, 2.983, 3.333),
    "build_char_213_mostma": (2.300, 2.416, 2.533),
    "build_char_274_astesi": (.867, 1.000, 1.167),
    "build_char_1032_excu2": (1.533, 1.733, 1.933),
    "build_char_4193_lemuen": (2.000, 2.167, 2.333),
    # Młynar keeps his eyes shut from 3.4 to 7.2 seconds in Relax.
    "build_char_4064_mlynar": (3.233, 3.450, 7.433),
    "build_char_293_thorns": (1.867, 2.100, 2.333),
    "build_char_1040_blaze2": (1.733, 1.917, 2.200),
    "build_char_4146_nymph": (2.033, 2.350, 2.667),
    "build_char_134_ifrit": (1.167, 1.267, 1.433),
    "build_char_1038_whitw2": (1.233, 1.417, 1.567),
    "build_char_003_kalts": (1.267, 1.383, 1.467),
    "build_char_1042_phatm2": (2.667, 2.867, 3.067),
    "build_char_4116_blkkgt": (1.133, 1.467, 1.767),
    "build_char_204_platnm": (1.567, 1.733, 1.900),
    "build_char_2027_wang": (2.667, 2.917, 3.200),
    "build_char_4228_closur": (1.333, 1.733, 2.033),
}

BLINK_DURATION = .20
CLOSED_PHASE = .44


def blink_phase(elapsed):
    """Return the one-shot blink phase, or None outside the blink."""
    return elapsed / BLINK_DURATION if 0. < elapsed < BLINK_DURATION else None


def eyelid_closure(phase):
    """Close in 70 ms, briefly meet, then ease back open."""
    if phase is None:
        return 0.
    linear = max(0., min(1., phase/.35, (1.-phase)/.48))
    return linear*linear*(3.-2.*linear)
