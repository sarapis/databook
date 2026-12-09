@extends('layout')

@section('head')
	<meta name="description" content="NYC City Council hearing calendar — upcoming committee hearings with linked legislation from intro.nyc" />
	<style>
		.hearing-card {
			background: #fff;
			border: 1px solid #e3e7ee;
			border-radius: 8px;
			padding: 16px 20px;
			margin-bottom: 12px;
			transition: box-shadow 0.15s ease;
		}
		.hearing-card:hover { box-shadow: 0 2px 8px rgba(0,0,0,0.08); }
		.hearing-card.past { opacity: 0.92; }
		.hearing-card.today { border-left: 4px solid #162E51; }
		.hearing-card.deferred { border-left: 4px solid var(--db-warning); background: var(--db-warning-bg); }
		.hearing-card.deferred .hearing-committee { text-decoration: line-through; text-decoration-thickness: 1px; }
		.hearing-date { font-weight: 600; color: #162E51; }
		.hearing-committee { font-size: 1.1rem; font-weight: 600; }
		.hearing-meta { font-size: 0.85rem; color: #6c757d; }
		.hearing-agenda-toggle { cursor: pointer; color: #162E51; font-size: 0.85rem; }
		.hearing-agenda-toggle:hover { text-decoration: underline; }
		.hearing-agenda { display: none; margin-top: 10px; padding: 10px 14px; background: #f8f9fa; border-radius: 6px; }
		.hearing-agenda.show { display: block; }
		.agenda-item { margin-bottom: 6px; font-size: 0.9rem; }
		.agenda-item .matter-file { font-weight: 600; color: #162E51; }
		.badge-upcoming { background: #162E51; color: #fff; }
		.badge-past { background: #adb5bd; color: #fff; }
		.badge-today { background: #28a745; color: #fff; }
		.badge-deferred { background: var(--db-warning-fg); color: #fff; }
		.deferred-note { font-size: 0.85rem; color: var(--db-warning-fg); margin-top: 6px; }
		.hearing-links a { font-size: 0.85rem; margin-right: 12px; }
		.date-group { margin-top: 24px; margin-bottom: 8px; padding-bottom: 4px; border-bottom: 2px solid #162E51; }
		.date-group h5 { margin: 0; color: #162E51; font-weight: 700; }
		.filter-bar { margin-bottom: 20px; }
		#hearing-count { font-weight: 600; color: #162E51; }
		#calendar-status { font-size: 0.85rem; color: #6c757d; margin-top: 6px; }
		.skeleton { background: linear-gradient(90deg, #f0f0f0 25%, #e0e0e0 50%, #f0f0f0 75%); background-size: 200% 100%; animation: shimmer 1.5s infinite; border-radius: 6px; height: 80px; margin-bottom: 12px; }
		@keyframes shimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }
		.briefing-callout { background: linear-gradient(135deg, #162E51 0%, #1a3a6a 100%); color: #fff; border-radius: 8px; padding: 20px 24px; margin-bottom: 24px; }
		.briefing-callout h5 { color: #fff; margin-bottom: 8px; }
		.briefing-callout p { opacity: 0.9; margin-bottom: 0; font-size: 0.95rem; }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	<div class="inner_container">
		<div class="container">
			<div class="row justify-content-center">
				<div class="col-md-11 organization_data">
					<h1 class="main_hdr">City Council Hearings</h1>
					<p>Upcoming and recent NYC City Council committee hearings with linked legislation, in New York time. Data sourced from <a href="https://github.com/jehiah/nyc_legislation" target="_blank">NYC Legislation</a> (a mirror of the Council's Legistar calendar), copied by Databook four times a day. View legislation details on <a href="https://intro.nyc" target="_blank">intro.nyc</a>.</p>
					{{-- Calendars (Following plan §8.4): the stored copy, api routers/council_calendar.py. --}}
					<p class="mb-0"><i class="bi bi-calendar-plus" aria-hidden="true"></i> <a href="{{ \App\Custom\DatabookAPI::url('/get/council/hearings.ics') }}">Add every Council hearing to your calendar</a>, or a committee's from its card below (iCal; calendar apps check for changes on their own schedule, Google about once a day, so a hearing deferred since may still show). To get an email instead, follow a committee or a bill from <a href="{{ route('my.following') }}#follow-new">What you follow</a>.</p>
				</div>
			</div>

			{{-- Briefing callout --}}
			<div class="row justify-content-center">
				<div class="col-md-11">
					<div class="briefing-callout">
						<h5><i class="bi bi-file-earmark-bar-graph"></i> Hearing Data Briefings</h5>
						<p>Generate a data brief for any hearing below: its agenda, and the agency its committee oversees, with that agency's contracts (as its Procurement tab states them) and recent City Record notices. Use the <strong>"Generate Briefing"</strong> link on any hearing card, or ask the <a href="{{ route('mcp') }}" style="color: #7db8ff;">Databook MCP</a> to <code style="color: #cde;">get_hearing_briefing</code>.</p>
					</div>
				</div>
			</div>

			{{-- Filter --}}
			<div class="row justify-content-center">
				<div class="col-md-11 filter-bar">
					<div class="d-flex align-items-center gap-3 flex-wrap">
						<span id="hearing-count">Loading...</span>
						<div class="form-check form-switch ms-3">
							<input class="form-check-input" type="checkbox" id="showPast" checked>
							<label class="form-check-label small" for="showPast">Show past hearings</label>
						</div>
						<input type="text" class="form-control form-control-sm ms-3" id="committeeFilter" placeholder="Filter by committee..." style="max-width: 250px;">
					</div>
					<div id="calendar-status"></div>
				</div>
			</div>

			{{-- Hearing list --}}
			<div class="row justify-content-center">
				<div class="col-md-11" id="hearing-list">
					<div class="skeleton"></div>
					<div class="skeleton"></div>
					<div class="skeleton"></div>
				</div>
			</div>
		</div>
	</div>
@endsection

@section('scripts')
<script>
$(document).ready(function() {
	var hearingsData = [];
	var calendar = {};
	var apiBase = {{ Js::from(config('apis.fapi_public_entry', 'https://api.databook.nyc')) }};
	var icsBase = {{ Js::from(\App\Custom\DatabookAPI::url('/get/council/hearings.ics')) }};
	// "Today" is New York's date as the api states it (calendar.today), never the
	// browser's clock: the old page read the browser's UTC date, so after 20:00 in New York
	// "Today" was already tomorrow.
	var today = '';

	function esc(s) {
		return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
			return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
		});
	}

	// Money as the pages print it: millions with one decimal, else whole dollars.
	function money(v) {
		if (v === null || v === undefined) return 'n/a';
		var n = Number(v);
		if (Math.abs(n) >= 1e6) return '$' + (n / 1e6).toLocaleString('en-US', {minimumFractionDigits: 1, maximumFractionDigits: 1}) + 'M';
		return '$' + Math.round(n).toLocaleString('en-US');
	}

	function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

	function fetchHearings() {
		$.ajax({
			url: apiBase + '/pipeline/hearings?days_ahead=30&days_behind=14',
			success: function(data) {
				calendar = data || {};
				hearingsData = calendar.events || [];
				today = calendar.today || '';
				renderHearings();
			},
			error: function(xhr) {
				var msg = (xhr.responseJSON && xhr.responseJSON.error) || 'Unable to load hearing data. Please try again later.';
				$('#hearing-list').html('<div class="alert alert-warning">' + esc(msg) + '</div>');
				$('#hearing-count').text('Error');
			}
		});
	}

	function statusLine() {
		var deferred = calendar.deferred_count || 0;
		var parts = [];
		if (deferred) {
			parts.push('<strong>' + deferred + ' of the ' + plural(calendar.upcoming_count || 0, 'upcoming hearing') +
				(deferred === 1 ? ' is' : ' are') + ' marked DEFERRED</strong> by the Council and will not be held as listed.');
		}
		var asOf = calendar.calendar_synced ? 'as of the mirror\'s last calendar sync, ' + esc(calendar.calendar_synced)
			: 'the mirror\'s last sync time could not be read';
		parts.push('Each status is the event\'s own on the Council\'s Legistar calendar (' + asOf + '). ' +
			'A hearing can be deferred after that: confirm on the <a href="' + esc(calendar.calendar_url) +
			'" target="_blank">Council\'s calendar</a>. Times are New York time.');
		if (calendar.unknown_count) {
			parts.push(plural(calendar.unknown_count, 'event') + ' could not be read, so ' +
				(calendar.unknown_count === 1 ? 'its' : 'their') + ' status is unknown.');
		}
		if (calendar.unread_years && calendar.unread_years.length) {
			parts.push('The calendar for ' + esc(calendar.unread_years.join(', ')) + ' could not be read, so its hearings are missing here.');
		}
		return parts.join(' ');
	}

	function renderHearings() {
		var showPast = $('#showPast').is(':checked');
		var filter = $('#committeeFilter').val().toLowerCase();

		var filtered = hearingsData.filter(function(h) {
			if (!showPast && h.is_past) return false;
			if (filter && h.committee.toLowerCase().indexOf(filter) === -1) return false;
			return true;
		});
		var shownDeferred = filtered.filter(function(h) { return h.deferred && !h.is_past; }).length;

		$('#hearing-count').text(plural(filtered.length, 'hearing') +
			(shownDeferred ? ' (' + shownDeferred + ' upcoming deferred)' : ''));
		$('#calendar-status').html(statusLine());

		if (filtered.length === 0) {
			$('#hearing-list').html('<p class="text-muted">No hearings match your filters.</p>');
			return;
		}

		var html = '';
		var currentDate = '';

		filtered.forEach(function(h) {
			var isToday = h.date === today;
			// A DEFERRED event leads with that, whatever its date: the Council's own
			// calendar says it will not be held as listed.
			var isDeferred = h.status === 'deferred';
			var statusBadge = isDeferred ? '<span class="badge badge-deferred">DEFERRED</span>'
				: isToday && !h.is_past ? '<span class="badge badge-today">Today</span>'
				: h.is_past ? '<span class="badge badge-past">Past</span>'
				: '<span class="badge badge-upcoming">Upcoming</span>';

			// Date group header
			if (h.date !== currentDate) {
				currentDate = h.date;
				var d = new Date(h.date + 'T12:00:00');
				var dateLabel = new Intl.DateTimeFormat('en-US', { weekday: 'long' }).format(d) + ', ' + DBDate.date(h.date);
				var todayBadge = isToday ? ' <span class="badge badge-today">Today</span>' : '';
				html += '<div class="date-group"><h5>' + dateLabel + todayBadge + '</h5></div>';
			}

			var cls = 'hearing-card' + (h.is_past ? ' past' : '') + (isToday ? ' today' : '') + (isDeferred ? ' deferred' : '');
			html += '<div class="' + cls + '" id="hearing-' + esc(h.event_id) + '">';
			html += '<div class="d-flex justify-content-between align-items-start">';
			html += '<div>';
			html += '<div class="hearing-committee">' + esc(h.committee) + '</div>';
			html += '<div class="hearing-meta">';
			html += '<i class="bi bi-clock"></i> ' + esc(h.when || h.time || 'TBD');
			if (h.location) html += ' &middot; <i class="bi bi-geo-alt"></i> ' + esc(h.location);
			if (h.agenda_count > 0) html += ' &middot; ' + plural(h.agenda_count, 'agenda matter');
			html += '</div>';
			if (isDeferred) html += '<div class="deferred-note"><i class="bi bi-exclamation-triangle"></i> The Council\'s calendar marks this meeting deferred: it will not be held as listed.</div>';
			if (h.status === 'unknown') html += '<div class="hearing-meta">Details could not be read; date, time and committee are the calendar listing\'s.</div>';
			html += '</div>';
			html += '<div>' + statusBadge + '</div>';
			html += '</div>';

			// Links row
			html += '<div class="hearing-links mt-2">';
			if (h.legistar_url) html += '<a href="' + esc(h.legistar_url) + '" target="_blank"><i class="bi bi-box-arrow-up-right"></i> Legistar</a>';
			if (h.agenda_file) html += '<a href="' + esc(h.agenda_file) + '" target="_blank"><i class="bi bi-file-pdf"></i> Agenda PDF</a>';
			if (h.video_path) html += '<a href="' + esc(h.video_path) + '" target="_blank"><i class="bi bi-camera-video"></i> Video</a>';
			if (h.committee) html += '<a href="' + esc(icsBase + '?committee=' + encodeURIComponent(h.committee)) + '"><i class="bi bi-calendar-plus"></i> Committee calendar</a>';
			if (h.event_id) html += '<a href="#" class="briefing-link" data-event-id="' + esc(h.event_id) + '"><i class="bi bi-file-earmark-bar-graph"></i> Generate Briefing</a>';
			html += '</div>';

			// Agenda matters (procedural entries and repeat listings are folded by the api)
			var items = (h.agenda_items || []).concat(h.recorded_items || []);
			if (items.length > 0) {
				html += '<div class="hearing-agenda-toggle mt-2" data-event-id="' + esc(h.event_id) + '" data-count="' + items.length + '"><i class="bi bi-chevron-down"></i> View Agenda (' + plural(items.length, 'matter') + ')</div>';
				html += '<div class="hearing-agenda" id="agenda-' + esc(h.event_id) + '">';
				(h.agenda_items || []).forEach(function(item) { html += agendaItem(item); });
				if (h.recorded_items && h.recorded_items.length) {
					html += '<div class="small text-muted mt-2 mb-1">Also recorded at the meeting, not on the printed agenda:</div>';
					h.recorded_items.forEach(function(item) { html += agendaItem(item); });
				}
				html += '</div>';
			}

			html += '</div>';
		});

		$('#hearing-list').html(html);

		$('.briefing-link').click(function(e) {
			e.preventDefault();
			showBriefingModal(String($(this).data('event-id')));
		});
		$('.hearing-agenda-toggle').click(function() {
			var id = String($(this).data('event-id'));
			var box = $('#agenda-' + id).toggleClass('show');
			$(this).html(box.hasClass('show') ? '<i class="bi bi-chevron-up"></i> Hide Agenda'
				: '<i class="bi bi-chevron-down"></i> View Agenda (' + plural(Number($(this).data('count')), 'matter') + ')');
		});
	}

	function agendaItem(item) {
		var out = '<div class="agenda-item">';
		out += '<span class="matter-file">' + esc(item.matter_file) + '</span>';
		if (item.matter_type) out += ' <span class="text-muted small">(' + esc(item.matter_type) + ')</span>';
		if (item.intro_link) out += ' <a href="' + esc(item.intro_link) + '" target="_blank" title="View on intro.nyc"><i class="bi bi-link-45deg"></i></a>';
		out += '<div class="text-muted small">' + esc(item.matter_name) + '</div>';
		if (item.action) out += '<div class="small">Action: ' + esc(item.action) + '</div>';
		return out + '</div>';
	}

	function showBriefingModal(eventId) {
		var hearing = hearingsData.find(function(h) { return String(h.event_id) === eventId; });
		if (!hearing) return;

		var modal = `
<div class="modal fade" id="briefingModal" tabindex="-1">
  <div class="modal-dialog modal-lg modal-dialog-scrollable">
    <div class="modal-content">
      <div class="modal-header" style="background: #162E51; color: #fff;">
        <h5 class="modal-title"><i class="bi bi-file-earmark-bar-graph"></i> Hearing Data Briefing</h5>
        <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal"></button>
      </div>
      <div class="modal-body" id="briefing-body">
        <h5>${esc(hearing.committee)}</h5>
        <p class="text-muted">${esc(hearing.when || hearing.date)} · ${esc(hearing.location)}</p>
        <hr>
        <div class="text-center py-4">
          <div class="spinner-border text-primary" role="status"></div>
          <p class="mt-2 text-muted">Reading the agenda and the overseen agency's data...</p>
        </div>
      </div>
      <div class="modal-footer">
        <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
      </div>
    </div>
  </div>
</div>`;

		$('#briefingModal').remove();
		$('body').append(modal);
		var bsModal = new bootstrap.Modal(document.getElementById('briefingModal'));
		bsModal.show();

		$.ajax({
			url: apiBase + '/pipeline/hearing-briefing/' + encodeURIComponent(eventId) + '?year=' + encodeURIComponent(hearing.year || hearing.date.slice(0, 4)),
			success: function(data) {
				renderBriefing(data, hearing);
			},
			error: function(xhr) {
				var msg = (xhr.responseJSON && xhr.responseJSON.error) || 'Unable to generate briefing';
				$('#briefing-body').html(`
					<h5>${esc(hearing.committee)}</h5>
					<p class="text-muted">${esc(hearing.when || hearing.date)}</p>
					<hr>
					<div class="alert alert-warning"><i class="bi bi-exclamation-triangle"></i> ${esc(msg)}</div>
				`);
			}
		});
	}

	function renderBriefing(data, hearing) {
		var isDeferred = data.status === 'deferred';
		var html = '';
		html += '<h5>' + esc(data.committee) + (isDeferred ? ' <span class="badge badge-deferred">DEFERRED</span>' : '') + '</h5>';
		html += '<p class="text-muted">' + esc(data.when || data.date) + (data.location ? ' · ' + esc(data.location) : '') + '</p>';
		if (isDeferred) html += '<div class="alert alert-warning py-2 small">The Council\'s calendar marks this meeting deferred: it will not be held as listed. Confirm on the <a href="' + esc(data.calendar_url) + '" target="_blank">Council\'s calendar</a>.</div>';
		html += '<hr>';

		var bills = data.bills || [];
		html += '<h6><i class="bi bi-file-text"></i> Agenda (' + plural(bills.length, 'matter') + ')</h6>';
		if (bills.length) {
			html += '<div class="mb-3" style="background: #f8f9fa; padding: 12px; border-radius: 6px;">';
			bills.forEach(function(b) { html += agendaItem(b); });
			html += '</div>';
		} else {
			html += '<p class="small text-muted">No agenda matters are posted for this event yet.</p>';
		}

		if (data.agency_note) {
			html += '<div class="alert alert-info mt-3 small">' + esc(data.agency_note) + '</div>';
		}

		var agencies = data.agencies || [];
		if (agencies.length) {
			html += '<h6 class="mt-3"><i class="bi bi-building"></i> ' + (agencies.length === 1 ? 'The agency this committee oversees' : 'The agencies this committee oversees (' + agencies.length + ')') + '</h6>';
			html += '<p class="small text-muted">' + esc(data.context_note) + '</p>';
			agencies.forEach(function(a) {
				html += '<div class="card mb-3"><div class="card-header py-2" style="background: #e8edf3;"><a href="' + esc(a.profile_url) + '" target="_blank"><strong>' + esc(a.name) + '</strong></a></div>';
				html += '<div class="card-body py-2 small">';
				var p = a.procurement || {};
				if (p.available) {
					html += '<div class="mb-2"><span class="badge bg-primary">Contracts</span> Committed: <strong>' + money(p.committed) + '</strong> across ' + plural(p.committed_count, 'registered contract') + ', all years, at current value (else award). <a href="' + esc(p.url) + '" target="_blank">Procurement tab</a></div>';
					if (p.ceiling_count) {
						html += '<div class="mb-2">Master agreements: ' + p.ceiling_count + ', registered amounts ' + money(p.ceiling) + '; a limit is not money committed or paid, never added.</div>';
					}
					if (p.top && p.top.length) {
						html += '<div>Largest committed contracts:</div><table class="table table-sm table-borderless mb-2 small"><tbody>';
						p.top.forEach(function(c) {
							html += '<tr><td><a href="' + esc(c.url) + '" target="_blank">' + esc(c.contract_id) + '</a> ' + esc(c.title) + '</td><td class="text-muted">' + esc(c.vendor || 'vendor not stated') + '</td><td class="text-end">' + money(c.value) + '</td></tr>';
						});
						html += '</tbody></table>';
					}
				} else {
					html += '<div class="mb-2"><span class="badge bg-primary">Contracts</span> Not available right now (the source could not be read); not $0.</div>';
				}
				var n = a.notices || {};
				if (!n.available) {
					html += '<div><span class="badge bg-info">City Record notices</span> Not available right now (the query failed); not none.</div>';
				} else if (!n.rows.length) {
					html += '<div><span class="badge bg-info">City Record notices</span> None filed under this agency in the last 30 days.</div>';
				} else {
					html += '<div><span class="badge bg-info">City Record notices</span> Last 30 days (newest 3):</div>';
					n.rows.forEach(function(r) {
						html += '<div class="mt-1">' + esc(r.date) + ' [' + esc(r.section || 'section not stated') + '] <a href="' + esc(r.url) + '" target="_blank">' + esc(r.title) + '</a></div>';
					});
				}
				html += '</div></div>';
			});
			if (data.agencies_not_shown) html += '<p class="small text-muted">' + data.agencies_not_shown + ' more overseen ' + (data.agencies_not_shown === 1 ? 'agency is' : 'agencies are') + ' not shown.</p>';
		}

		if (data.not_included && data.not_included.length) {
			html += '<p class="small text-muted mt-3"><strong>Not in this brief:</strong> ' + esc(data.not_included.join('; ')) + '.</p>';
		}

		$('#briefing-body').html(html);
	}

	// Event handlers
	$('#showPast').change(renderHearings);
	$('#committeeFilter').on('input', renderHearings);

	// Load data
	fetchHearings();
});
</script>
@endsection
