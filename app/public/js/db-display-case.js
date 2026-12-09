/**
 * DBDisplayCase: a NAME or a building's ADDRESS as the City publishes it, in capitals, shown in normal case
 * (owner, 2026-12-04): DBDisplayCase.name('THE HENDRIK CONDOMINIUM') is 'The Hendrik Condominium',
 * DBDisplayCase.address('W 72ND ST') is 'W 72nd St'. Loaded in every page's head (sub/head.blade.php); the maps use it
 * through DBMapShell.ui.place / .name / .address, the address search (js/db-address.js) for its suggestions.
 */
(function () {
	'use strict';
	// ── display case (begin) ── A NAME or a building's ADDRESS in normal case (owner, 2026-12-04: "121 CENTRAL PARK
	// WEST" reads "121 Central Park West" on every page and map). The twin of api/modules/displaycase.py and
	// App\Custom\DisplayCase::name/address: ONE rule, pinned to app/tests/fixtures/display-case.json by
	// api/tests/test_display_case_twins.py, which runs this block under node and checks these word lists are the
	// Python's. Display only: never key, compare or search on the result. No lookbehind: older Safari lacks it.
	var NAME_ACRONYMS = "ACS ADA AI AIDS ALS AM AT&T BBL BIC BIN BOA BOE BPL BXDA CBO CCHR CCRB CDA CEO CFB CFO CJCC CPA CT CUNY CWA DA DANY DCA DCAS DCP DDC DEI DEP DFTA DGS DHS DJJ DOB DOC DOE DOF DOH DOHMH DOI DOITT DOP DOS DOT DPR DSNY DSS DVS DYCD EDC EEO EEPC EMS EMT EOC FDNY FLSA FM GIS HDA HHC HIV HMH HPD HR HRA HS HUD HVAC I IBM IBO ID II III IIIA IIIB IS IT IV IX JHS KCDA LLC LLP LP LPC M/WBE MA MOCS MOPD MS MTA MWBE NA NJ NM NY NYC NYCHA NYPD NYPL NYS OATH OCB OCME OEM OLR OMB OMLR OTI PA PC PLLC PS PVB QPL SBS SCA TLC TV UFT US USA V VI VII VIII X XI XII YMCA YWCA";
	var NAME_ABBREVIATIONS = "ST=St MR=Mr MRS=Mrs DR=Dr JR=Jr SR=Sr BLVD=Blvd PKWY=Pkwy HWY=Hwy FT=Ft MT=Mt BKLYN=Bklyn CTR=Ctr PL=Pl RD=Rd LN=Ln SQ=Sq PLZ=Plz PK=Pk TPKE=Tpke HTS=Hts FWY=Fwy BCH=Bch XPWY=Xpwy MC=Mc";
	var ADDRESS_WORDS = "CT=Ct GAR=GAR";
	var NAME_SMALL = "a an and as at by de for in of on or the to with";
	window.DBDisplayCase = (function () {
		function set(s) { var o = Object.create(null); s.split(/\s+/).forEach(function (w) { o[w] = true; }); return o; }
		function pairs(s) { var o = Object.create(null); s.split(/\s+/).forEach(function (p) { var i = p.indexOf('='); o[p.slice(0, i)] = p.slice(i + 1); }); return o; }
		var ACR = set(NAME_ACRONYMS), ABBR = pairs(NAME_ABBREVIATIONS), ADDR = pairs(ADDRESS_WORDS), SMALL = set(NAME_SMALL);
		var TOKEN = /[A-Za-z0-9][A-Za-z0-9'#&]*/g;
		var RUN1 = /(^|[^A-Za-z0-9])([A-Z0-9][A-Z0-9'#&]*(?:[ \t&,.\/()\-]+[A-Z0-9][A-Z0-9'#&]*)*)(?![A-Za-z0-9'#&])/g;
		function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
		function word(w, first, address) {
			var q = w.indexOf("'");
			if (q >= 0) {
				var base = w.slice(0, q), rest = w.slice(q + 1);
				if (rest === 'S') return word(base, first, address) + "'s";        // SUPERVISOR'S, MCDONALD'S
				if (base.length === 1 && rest.length > 1 && /^[A-Za-z]+$/.test(rest)) return base + "'" + rest[0] + rest.slice(1).toLowerCase();
			}
			var core = w.replace(/#+$/, ''), m;
			if (address && has(ADDR, core)) return ADDR[core] + w.slice(core.length);
			if (has(ACR, core) || has(ACR, w)) return w;
			if ((m = /^(\d+)(ST|ND|RD|TH)$/.exec(w))) return m[1] + m[2].toLowerCase();
			if (/\d/.test(w)) return w;                                             // 12A, 05624Z0002
			if (has(ABBR, core)) return ABBR[core] + w.slice(core.length);
			if (core.length === 1) return w;                                        // an initial; Avenue A
			if (/^MC[A-Z]{2,}$/.test(core)) return 'Mc' + core[2] + core.slice(3).toLowerCase() + w.slice(core.length);
			var letters = w.replace(/[^A-Z]/g, '');
			if (letters && !/[AEIOUY]/.test(letters)) return w;                     // NYPD, DSNY
			var low = w.toLowerCase();
			if (!first && has(SMALL, low)) return low;
			return low.charAt(0).toUpperCase() + low.slice(1);
		}
		function cased(s, address) {
			var first = true;
			return s.replace(TOKEN, function (w) { var out = word(w, first, address); if (/[A-Z]/.test(w)) first = false; return out; });
		}
		function ordinary(w) {
			var core = w.split("'")[0].replace(/#+$/, '');
			return !has(ACR, core) && !/\d/.test(core) && core.length >= 3 && /[AEIOUY]/.test(core);
		}
		return {
			name: function (s) {
				if (s == null) return s;
				s = String(s);
				return !s || s !== s.toUpperCase() || !/[A-Z]/.test(s) ? s : cased(s, false);
			},
			address: function (s) {
				if (s == null) return s;
				s = String(s);
				if (!s || !/[A-Z]/.test(s)) return s;
				if (s === s.toUpperCase()) return cased(s, true);
				return s.replace(RUN1, function (all, pre, run) {
					return pre + ((run.match(TOKEN) || []).some(ordinary) ? cased(run, true) : run);
				});
			}
		};
	})();
	// ── display case (end) ──
})();
