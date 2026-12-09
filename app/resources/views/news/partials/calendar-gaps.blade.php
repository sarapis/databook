{{-- A calendar part the api could not read (NewsPage::calendarGaps): said, never shown as an empty day. --}}
@if (!empty($gaps))<div class="db-news-empty mb-3" role="status">{{ $gaps }}</div>@endif
