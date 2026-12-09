/* One rule for counting NYC Jobs postings, shared by /jobs and the Jobs Dashboard.

   nycjobs has one row per LISTING: the portal lists most postings twice (Internal and
   External) under one Job ID, so counting rows read "of 2,697 jobs" for 1,390 postings
   (2026-10-12), and the Dashboard said "2,686 open positions" beside /jobs' 1,176
   (2026-11-17). Fold by Job ID: a reposted ID's latest dates win; it is open while any
   listing is; one with no Post Until date is open, one whose date does not parse is not
   (modules/jobpostings' SQL rule: the two disagreed, review 2026-11-20 L21). Closed
   postings are not counted.
   The MCP's search_jobs folds by the same rule (test_jobs_postings.py pins all three). */
(function (root) {
	var MONTHS = {JAN:0,FEB:1,MAR:2,APR:3,MAY:4,JUN:5,JUL:6,AUG:7,SEP:8,OCT:9,NOV:10,DEC:11};
	function parsePostUntil(s) {   // "05-DEC-2026" -> Date, or null
		var m = /^(\d{1,2})-([A-Za-z]{3})-(\d{4})$/.exec((s || '').trim());
		if (!m || !(m[2].toUpperCase() in MONTHS)) return null;
		return new Date(+m[3], MONTHS[m[2].toUpperCase()], +m[1]);
	}
	function postedTime(s) {       // "10/06/2026" -> ms, or 0
		var p = (s || '').split('/');
		if (p.length < 3) return 0;
		return new Date(p[2].length === 2 ? '20' + p[2] : p[2], p[0] - 1, p[1]).getTime();
	}
	function fold(listings) {
		var byId = {}, order = [];
		listings.forEach(function (j) {
			var key = j.jobId || ('row-' + order.length);
			var p = byId[key];
			if (!p) {
				p = byId[key] = Object.assign({}, j, {postingTypes: [], listings: 0, _until: null, _noUntil: false});
				order.push(key);
			}
			p.listings++;
			if (j.postingType && p.postingTypes.indexOf(j.postingType) < 0) p.postingTypes.push(j.postingType);
			if (postedTime(j.postingDate) > postedTime(p.postingDate)) p.postingDate = j.postingDate;
			var u = parsePostUntil(j.postUntil);
			if (!(j.postUntil || '').trim()) p._noUntil = true;
			else if (u && (!p._until || u > p._until)) { p._until = u; p.postUntil = j.postUntil; }
		});
		var today = new Date(); today.setHours(0, 0, 0, 0);
		var open = [], closed = 0;
		order.forEach(function (k) {
			var p = byId[k];
			p.postingType = p.postingTypes.sort().join(' & ');
			if (p._noUntil || (p._until && p._until >= today)) open.push(p); else closed++;
		});
		return {open: open, closed: closed, listings: listings.length};
	}
	root.DBJobPostings = {fold: fold, parsePostUntil: parsePostUntil};
})(typeof window !== 'undefined' ? window : globalThis);
