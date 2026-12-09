<!DOCTYPE html>
{{-- The Workspace's full-width page (phase A of the Workspace redesign, owner
     2026-10-06, from the approved mock): an app bar across the top and the
     Workspace menu down the left, both drawn by <x-db.workspace>, which every
     view on this layout wraps its content in. No public header, submenu or
     footer: those are the public pages' (layout.blade.php), which share only
     the <head> (sub/head).

     @extends('layouts.workspace')
     @section('content') <x-db.workspace section="review"> …page… </x-db.workspace> @endsection --}}
<html lang="{{ str_replace('_', '-', app()->getLocale()) }}">
<head>
	{{-- One tab format on every Workspace page, "Page · Databook" (design review 2026-12-03, m3; App\Custom\TabTitle). --}}
	@php $pagetitle = \App\Custom\TabTitle::workspace($pagetitle ?? null); $dbWorkspaceTitle = $pagetitle; @endphp
	@include('sub.head')
	{{-- Before the first paint: a menu the person collapsed stays collapsed, with no
	     flash of the open one. Storage can be refused (a private window): then
	     the menu is simply open. --}}
	<script>try { if (localStorage.getItem('db-ws-rail') === 'collapsed') document.documentElement.classList.add('db-ws-rail-collapsed'); } catch (e) {}</script>
</head>
<body class="db-app">
	@include('sub.view-as-bar')
	<a class="db-skip-link" href="#wsMain">Skip to content</a>
	@yield('content')
	@yield('scripts')
</body>
</html>
