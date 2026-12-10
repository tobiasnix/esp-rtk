# SPDX-License-Identifier: AGPL-3.0-only
"""Assert the exact #105 HTTP-age seams before comparing frozen router hashes."""


def original_accuracy_poll_source(source):
    seams = (
        ('atStart=store.state.live,startedAt=performance.now();try{',
         'atStart=store.state.live;try{'),
        ('acceptLive(agePreviousAccuracy(live,performance.now()-startedAt));',
         'acceptLive(live);'),
    )
    for current, original in seams:
        if source.count(current) != 1:
            raise AssertionError("Missing or repeated exact #105 HTTP-age seam: " + current)
        source = source.replace(current, original, 1)
    return source
