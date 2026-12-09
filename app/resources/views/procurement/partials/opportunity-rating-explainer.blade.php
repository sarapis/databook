{{-- How the 1-10 opportunity rating is calculated, in plain words: the panel body of every
     Calculated mark on a rating (the list's column header, an entry's own rating).
     The numbers are modules/opportunities.py's RATING_PART_MAX, AI_CODING_WEIGHT, OSS_WEIGHT,
     AUTO_FACTOR and SIZE_BANDS; test_provenance_mark_panels.py pins this text to them. --}}
<dl>
    <dt>Rating</dt>
    <dd>Out of 10, with the same fixed bands every day (not a ranking against other entries): opportunity strength (up to 7 points) plus size (up to 3), rounded.</dd>
    <dt>Open source</dt>
    <dd>Up to 3.5 points, from the best candidate: strong 3.5, partial 2.1, adjacent 1.05.</dd>
    <dt>AI coding</dt>
    <dd>Up to 3.5 points: a strong opportunity 3.5, a possible one 1.75.</dd>
    <dt>Not reviewed</dt>
    <dd>A candidate or assessment marked AI, not yet reviewed by a person, counts 90%; a reviewed one counts in full.</dd>
    <dt>Size</dt>
    <dd>Up to 3 points, from committed money only: $10M or more 3, $1M to $10M 2, $100K to $1M 1, less 0. A master agreement's registered amount is not committed money and adds nothing; a solicitation uses the committed value of the contract it likely replaces.</dd>
    <dt>No rating</dt>
    <dd>Shown "—" when no open-source candidate or AI-coding opportunity is on record.</dd>
</dl>
