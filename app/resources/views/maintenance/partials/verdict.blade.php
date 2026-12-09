{{-- One verdict, as the public evals state it (api/modules/evalpublic): the verdict
     AFTER REVIEW, its group (right / failed / not judged) from the payload, and "after
     review" where a person overrode the judge. Never who, never why (owner M8).
     $v: {verdict, group, after_review}. $compact: the word only for a dense cell. --}}
@php
    $tone = ['right' => 'success', 'failed' => (($v['verdict'] ?? '') === 'wrong' ? 'danger' : 'warning'), 'not judged' => 'neutral'][$v['group'] ?? 'not judged'] ?? 'neutral';
    $word = ($v['group'] ?? '') === 'not judged' ? 'not judged' : str_replace('_', ' ', $v['verdict'] ?? '');
@endphp
<x-db.badge :tone="$tone">{{ $word }}</x-db.badge>@if (!empty($v['after_review']))<span class="db-meta"> after review</span>@endif
