<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;

/**
 * The Databook Ops site's MCP tools and Chat sections artifacts
 * (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P3). Read-only and public. Every list and
 * count is the api's (api/modules/chattools.py): the tools are the MCP server's own
 * registry, the sections a reviewed seed file. No defect list (owner, 2026-10-13).
 * Cached as PublicEvals caches: only a payload the api actually served, 5 minutes.
 */
class MaintenanceCatalog extends Controller
{
	/** GET /sites/ops/mcp-tools */
	public function tools(Request $request)
	{
		$body = PublicEvals::read('/oce/mcp/tools', 'public_mcp:tools', 'tools');
		return view('maintenance.mcp-tools', [
			'available' => $body !== null,
			'tools' => $body['tools'] ?? [],
			'offeredCount' => $body['offered'] ?? 0,
			'pagetitle' => 'MCP tools | Databook Ops',
			'metaDescription' => "Every tool Databook's MCP server offers AI assistants: what each one answers about New York City government, and which Ask Databook sections use it.",
		]);
	}

	/** GET /sites/ops/chat-sections */
	public function sections(Request $request)
	{
		$body = PublicEvals::read('/oce/mcp/sections', 'public_mcp:sections', 'sections');
		return view('maintenance.chat-sections', [
			'available' => $body !== null,
			'sections' => $body['sections'] ?? [],
			'pagetitle' => 'Chat sections | Databook Ops',
		]);
	}
}
