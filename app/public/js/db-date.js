/**
 * DBDate: dates as a reader sees them, ONE format site-wide, "March 31, 2030" (owner, 2026-12-04).
 * The twin of api/modules/datetext.py and App\Custom\DateText, pinned to app/tests/fixtures/date-text.json by
 * api/tests/test_date_text.py (which runs this file under node). Loaded in every page's head (sub/head.blade.php).
 *
 *   DBDate.date(v)      "March 31, 2030"
 *   DBDate.dateTime(v)  "March 31, 2030, 3:15 pm" (a date-only value stays a date)
 *   DBDate.month(v)     "March 2030"
 *   DBDate.monthDay(v)  "March 31", only where the line already gives the year
 *   DBDate.order(v)     "2030-03-31", the key a table sorts a formatted date by (never shown)
 *   DBDate.sentence(t)  every MM/DD/YYYY or YYYY-MM-DD inside a text written as date()
 *
 * A date-only value is read as written; a timestamp with an offset is shown in New York time. A value that does not
 * parse comes back unchanged; null and "" are null. Display only: never key, compare or search on the result.
 */
(function () {
	'use strict';
	var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June',
		'July', 'August', 'September', 'October', 'November', 'December'];
	var ISO = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|[+-]\d{2}(?::?\d{2})?)?)?$/;
	var COMPACT = /^(\d{4})(\d{2})(\d{2})$/;
	var US = /^(\d{1,2})\/(\d{1,2})\/(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?)?$/;
	var YM = /^(\d{4})-(\d{2})$/;
	var LONG = new RegExp('^(' + MONTHS.join('|') + ') (\\d{1,2}), (\\d{4})$');   // its own output read back
	// No lookbehind (older Safari): the character before is captured and put back.
	var IN_SENTENCE = /(^|[^\w\/-])(?:(\d{1,2})\/(\d{1,2})\/(\d{4})|(\d{4})-(\d{2})-(\d{2}))(?:(?:,?\s+|T)(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?([+-]\d{2}(?::?\d{2})?)?)?(?:\s*([AaPp][Mm])(?![A-Za-z])|(Z))?(?![\w:]))?(?![\w\/-]|\.\d)/g;
	// Left exactly as they are: a URL, a markdown link's target, and `code`.
	var KEEP = /https?:\/\/\S+|\]\([^)]*\)|`[^`]*`/g;

	function valid(y, m, d) {
		if (m < 1 || m > 12 || d < 1) return false;
		return d <= new Date(Date.UTC(y, m, 0)).getUTCDate();
	}
	// The wall-clock parts of an instant in New York.
	function inNY(ms) {
		var parts = {};
		new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', hourCycle: 'h23', year: 'numeric', month: 'numeric',
			day: 'numeric', hour: 'numeric', minute: 'numeric'}).formatToParts(new Date(ms)).forEach(function (p) { parts[p.type] = p.value; });
		return [+parts.year, +parts.month, +parts.day, [+parts.hour % 24, +parts.minute], false];
	}
	function parse(v) {
		if (v instanceof Date) {
			if (isNaN(v)) return null;
			// A Date at UTC midnight (new Date('2028-03-01')) is a DATE: read as written, never shifted.
			if (v.getUTCHours() === 0 && v.getUTCMinutes() === 0 && v.getUTCSeconds() === 0 && v.getUTCMilliseconds() === 0)
				return [v.getUTCFullYear(), v.getUTCMonth() + 1, v.getUTCDate(), null, false];
			return inNY(v.getTime());
		}
		if (typeof v !== 'string' && typeof v !== 'number') return null;
		var s = String(v).trim(), m;
		if ((m = ISO.exec(s))) {
			var y = +m[1], mo = +m[2], d = +m[3];
			if (!valid(y, mo, d)) return null;
			if (m[4] === undefined) return [y, mo, d, null, false];
			var h = +m[4], i = +m[5], sec = +(m[6] || 0);
			if (m[7]) {
				var off = 0;
				if (m[7] !== 'Z') {
					var t = m[7].replace(':', '');
					off = (t[0] === '+' ? 1 : -1) * (+t.slice(1, 3) * 60 + +t.slice(3, 5));
				}
				return inNY(Date.UTC(y, mo - 1, d, h, i, sec) - off * 60000);
			}
			return [y, mo, d, [h, i], false];
		}
		if ((m = COMPACT.exec(s))) return valid(+m[1], +m[2], +m[3]) ? [+m[1], +m[2], +m[3], null, false] : null;
		if ((m = US.exec(s))) {
			var uy = +m[3], um = +m[1], ud = +m[2];
			if (!valid(uy, um, ud)) return null;
			if (m[4] === undefined) return [uy, um, ud, null, false];
			var uh = +m[4];
			if (m[7]) uh = uh % 12 + (m[7].toLowerCase() === 'pm' ? 12 : 0);
			return [uy, um, ud, [uh, +m[5]], false];
		}
		if ((m = LONG.exec(s))) {
			var lm = MONTHS.indexOf(m[1]) + 1;
			return valid(+m[3], lm, +m[2]) ? [+m[3], lm, +m[2], null, false] : null;
		}
		if ((m = YM.exec(s)) && +m[2] >= 1 && +m[2] <= 12) return [+m[1], +m[2], 1, null, true];
		return null;
	}
	function blank(v) { return v === null || v === undefined || (typeof v === 'string' && v.trim() === ''); }
	function same(v) { return typeof v === 'string' ? v : null; }
	function pad(n) { return (n < 10 ? '0' : '') + n; }

	var DBDate = {
		date: function (v) {
			if (blank(v)) return null;
			var p = parse(v);
			if (!p || p[4]) return same(v);
			return MONTHS[p[1] - 1] + ' ' + p[2] + ', ' + p[0];
		},
		dateTime: function (v) {
			if (blank(v)) return null;
			var p = parse(v);
			if (!p || !p[3]) return DBDate.date(v);
			var h = p[3][0];
			return MONTHS[p[1] - 1] + ' ' + p[2] + ', ' + p[0] + ', ' + ((h % 12) || 12) + ':' + pad(p[3][1]) + ' ' + (h < 12 ? 'am' : 'pm');
		},
		month: function (v) {
			if (blank(v)) return null;
			var p = parse(v);
			return p ? MONTHS[p[1] - 1] + ' ' + p[0] : same(v);
		},
		monthDay: function (v) {
			if (blank(v)) return null;
			var p = parse(v);
			if (!p || p[4]) return same(v);
			return MONTHS[p[1] - 1] + ' ' + p[2];
		},
		order: function (v) {
			if (blank(v)) return '';
			var p = parse(v);
			return p ? p[0] + '-' + pad(p[1]) + '-' + pad(p[2]) : '';
		},
		sentence: function (t) {
			if (t === null || t === undefined || t === '') return t;
			function one(all, pre, um, ud, uy, iy, im, id, hh, mi, off, ap, z) {
				var y = uy ? +uy : +iy, mo = uy ? +um : +im, d = uy ? +ud : +id;
				if (!valid(y, mo, d)) return all;
				if (hh) {
					var h = +hh, n = +mi;
					if (n > 59 || h > (ap ? 12 : 23)) return all;
					// an instant: shown in New York time, as dateTime() does
					if (off || z) return pre + DBDate.dateTime(y + '-' + pad(mo) + '-' + pad(d) + ' ' + pad(h) + ':' + pad(n) + ':00' + (off || z));
					if (ap) h = h % 12 + (ap.toLowerCase() === 'pm' ? 12 : 0);
					if (h || n) return pre + DBDate.dateTime(y + '-' + pad(mo) + '-' + pad(d) + ' ' + pad(h) + ':' + pad(n));
				}
				return pre + MONTHS[mo - 1] + ' ' + d + ', ' + y;
			}
			var s = String(t), out = '', at = 0, k;
			KEEP.lastIndex = 0;
			while ((k = KEEP.exec(s))) {
				out += s.slice(at, k.index).replace(IN_SENTENCE, one) + k[0];
				at = k.index + k[0].length;
			}
			return out + s.slice(at).replace(IN_SENTENCE, one);
		}
	};
	window.DBDate = DBDate;
})();
