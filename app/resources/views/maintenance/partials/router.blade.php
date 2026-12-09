{{-- Whether the router chose the chat's tools in a run: measured from the run's own
     answers by the api (evalpublic.router_state), never from its label. --}}
@php $routerWord = ['on' => 'router on', 'shadow' => 'router in shadow', 'off' => 'router off'][$r['router'] ?? ''] ?? 'router unknown'; @endphp
{{ $routerWord }}
