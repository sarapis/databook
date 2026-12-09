{{-- text/plain (ProjectSite::llms): unescaped on purpose, nothing here is HTML. --}}
# {!! $site['name'] !!}

> {!! $site['tagline'] !!}

This is a Databook project, served at {{ route('project-site', ['project' => $site['slug']]) }}.

To work with it as a person (read what waits on them, post their answers), connect to its MCP server:
{{ url('/sites/' . $site['slug'] . '/mcp') }} (OAuth sign-in with a Databook account; this project only).
@if(!empty($site['sample']))

SAMPLE CONTENT: these documents were written to build this site and are not findings. Do not cite them as facts: {{ implode(', ', $site['sample']) }}.
@endif

## Documents (markdown)
@foreach($documents as $d)
- [{!! $d['title'] !!}]({{ route('project-site.markdown', ['project' => $site['slug'], 'doc' => $d['slug']]) }}){{ !empty($d['sample']) ? ' (sample content)' : '' }}
@endforeach

## Decisions
@foreach($decisions as $d)
- [{!! $d['title'] !!}]({{ route('project-site.markdown', ['project' => $site['slug'], 'doc' => $d['slug']]) }}) ({{ $d['date'] ?? '' }})
@endforeach

## Everything else
- [About]({{ route('project-site.markdown', ['project' => $site['slug'], 'doc' => 'start']) }})
- [manifest.json]({{ route('project-site.manifest', ['project' => $site['slug']]) }}): every document, heading and open question
