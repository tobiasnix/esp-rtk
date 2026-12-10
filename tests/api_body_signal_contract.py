# SPDX-License-Identifier: AGPL-3.0-only
"""Assert the exact #66 opt-in seams before comparing frozen transport hashes."""


def original_api_source(source):
    seams = (
        ('encodeURIComponent("/"+location.hash)', 'encodeURIComponent("/ui-v2"+location.hash)'),
        ('for(const method of ["json","text","blob","arrayBuffer"]){if(options.keepBodySignal&&typeof response[method]!=="function")continue;const read=',
         'for(const method of ["json","text","blob","arrayBuffer"]){const read='),
        ('if(!response.body&&!options.keepBodySignal)cleanup();',
         'if(!response.body)cleanup();'),
    )
    for current, original in seams:
        if source.count(current) != 1:
            raise AssertionError("Missing or repeated exact #66 API seam: " + current)
        source = source.replace(current, original, 1)
    if "keepBodySignal" in source:
        raise AssertionError("Unexpected #66 API opt-in behavior")
    return source
