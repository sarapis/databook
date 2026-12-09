<p>Thank you. The problem you reported on Databook has been fixed.</p>
<p><strong>Page:</strong> <a href="{{ $pageUrl }}">{{ $pageUrl }}</a><br>
<strong>About:</strong> {{ $about }}</p>
@if ($note !== '')
<p><strong>What changed:</strong> {{ $note }}</p>
@endif
<p><a href="{{ $mineUrl }}">See all your reports</a>.</p>
<p style="color:#595959">Databook is a nonprofit project of <a href="https://sarapis.org" style="color:#595959;">Sarapis</a> and is not affiliated with NYC government.</p>
