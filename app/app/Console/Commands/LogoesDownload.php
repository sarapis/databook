<?php

namespace App\Console\Commands;

use Illuminate\Console\Command;
use App\Custom\DatabookAPI;
Use App\Custom\Curl2 as Curl;

class LogoesDownload extends Command
{
    /**
     * The name and signature of the console command.
     *
     * @var string
     */
    protected $signature = 'logoes:download';

    /**
     * The console command description.
     *
     * @var string
     */
    protected $description = 'Command description';

    /**
     * Create a new command instance.
     *
     * @return void
     */
    public function __construct()
    {
        parent::__construct();
    }

    /**
     * Execute the console command.
     *
     * @return int
     */
    public function handle()
    {
		$orgs = DatabookAPI::req('/get/orgs/all');
		echo "\nLogoesDownload ===== " . date('Y-m-d H:i:s') . " =====================\n";
		if (!is_dir(public_path('img/logo/')))
			mkdir(public_path('img/logo/'), 0777, true);
		foreach ($orgs as $i=>$org)
		{
			if ($org['logo'])
			{
				$uu = json_decode(str_replace('\"', '"', $org['logo']), true);
				$fn = preg_replace('~\?.*~si', '', basename($uu[0]['url']));
				// ⚠ Saved WITH its real extension (2026-10-23): nginx serves /img/logo/<id> by
				// finding <id>.png|svg|jpg|gif, which types it (an SVG served untyped draws as a
				// broken image) and keeps it outside the page rate limit. test_org_logos.py.
				$base = public_path("img/logo/{$org['id']}");
				echo $base . ' ';
				if (!glob($base . '.*'))
				{
					$img = Curl::exec($uu[0]['url'], 'get');
					$ext = $img && strlen($img) > 30 ? self::extension($img) : null;
					if ($ext)
						file_put_contents("{$base}.{$ext}", $img);
					echo $org['id'] . ($ext ? '+; ' : '-; ') . "\n";
				}
				flush();
			}	
		}
        return 0;
    }

    /**
     * The file extension for an image's bytes, or null for anything that is not one we serve.
     * ⚠ Never SVG: an SVG is a document that can carry script, and the logo URLs come from
     * register data, so a downloaded one is not trusted to be inert. The SVGs already in
     * img/logo/ were checked by hand (2026-10-24); a new one is added the same way.
     */
    public static function extension(string $bytes): ?string
    {
        $mime = (new \finfo(FILEINFO_MIME_TYPE))->buffer($bytes);
        return ['image/png' => 'png', 'image/jpeg' => 'jpg', 'image/gif' => 'gif'][$mime] ?? null;
    }
}