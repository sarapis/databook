{!! '<' . '?xml version="1.0" encoding="UTF-8"?' . '>' !!}
{{-- /sitemap.xml (App\Http\Controllers\Sitemap). No lastmod: one stamped with today on
     every page told crawlers everything changed daily. --}}
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
@foreach ($urls as $u)
  <url><loc>{{ $u }}</loc></url>
@endforeach
</urlset>
