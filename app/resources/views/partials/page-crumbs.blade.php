{{-- A page's breadcrumbs: ONE renderer for the classic header and the shell. Shown when
     SiteNav::showCrumbs says so; otherwise drawn hidden, so js/db-project-trail.js can show
     them led by the project site this tab came from, on a page under that site's "Use the
     data" menu. data-from-project: already led by ?from= (ProjectReturn), so never led twice;
     drawn then as the project's orange strip (.is-project-trail), as the script draws it.
     The slot after them holds that script's "Back to the project" link.
     Included with: pcCrumbs, pcShow, pcClass. --}}
@php $pcFrom = \App\Custom\ProjectReturn::slug(); @endphp
@if (is_array($pcCrumbs) && count($pcCrumbs))
    <nav class="db-breadcrumb{{ $pcClass }}{{ $pcFrom ? ' is-project-trail' : '' }}" aria-label="breadcrumb" data-page-crumbs @unless ($pcShow) hidden @endunless @if ($pcFrom) data-from-project="{{ $pcFrom }}" @endif>
        @foreach ($pcCrumbs as $i => $br)
            @if ($pcFrom && $i === 0)
                {{-- the project, in its orange: what follows is Databook's own data --}}
                <a href="{{ $br[0] }}" class="db-crumb-project"><i class="bi bi-kanban" aria-hidden="true"></i> {{ $br[1] }}</a>
                @continue
            @endif
            @if ($i > 0)<span class="db-breadcrumb-sep{{ $pcFrom && $i === 1 ? ' db-crumb-project-sep' : '' }}">{{ $pcFrom && $i === 1 ? '›' : '/' }}</span>@endif
            @if (!$br[0])
                <span class="is-current" aria-current="page">{{ $br[1] }}</span>
            @else
                <a href="{{ $br[0] }}">{{ $br[1] }}</a>
            @endif
        @endforeach
    </nav>
@endif
<div class="db-project-back" data-project-back hidden></div>
