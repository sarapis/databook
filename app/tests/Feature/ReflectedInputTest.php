<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * Reader input that a page echoes back must never leave the place it was put
 * (Alix's full review 2026-11-10, H1). Both pages printed it raw, on the same origin
 * as /admin: the people search's path segment into an attribute and a JS string, the
 * organisations list's `?type=`/`?tag=` into JS strings. Neither page calls the api
 * while rendering, so these render with no stub.
 */
class ReflectedInputTest extends TestCase
{
    private const ATTR = '" autofocus onfocus=alert(1) x="';
    private const JS = '");alert(1);("';
    private const SQ = "');alert(1)//";

    public function test_the_people_search_term_stays_inside_its_attribute(): void
    {
        $html = $this->get('/people/search/' . rawurlencode(self::ATTR) . '/all')->assertOk()->getContent();
        $this->assertStringNotContainsString(self::ATTR, $html);
        $this->assertStringContainsString('value="&quot; autofocus onfocus=alert(1) x=&quot;"', $html);
    }

    public function test_the_people_search_term_stays_inside_the_script_s_string(): void
    {
        $html = $this->get('/people/search/' . rawurlencode(self::JS) . '/all')->assertOk()->getContent();
        $this->assertStringNotContainsString(self::JS, $html);
        $this->assertMatchesRegularExpression('~fapireq\("[^"]*\\\\u0022\);alert\(1\);\(\\\\u0022[^"]*", cb\)~', $html);
    }

    public function test_the_organisations_type_and_tag_stay_inside_their_strings(): void
    {
        $html = $this->get('/organizations/all?' . http_build_query(['type' => self::SQ, 'tag' => self::SQ]))
            ->assertOk()->getContent();
        $this->assertStringNotContainsString(self::SQ, $html);
        $this->assertStringContainsString('orgType.val("\u0027);alert(1)\/\/")', $html);
        // `?tag=` is no longer read at all: the subject tags are hidden until reviewed (owner,
        // 2026-11-14), so nothing reflects it, escaped or not.
        $this->assertStringNotContainsString('orgTag', $html);
    }

    public function test_an_array_where_a_string_belongs_is_ignored_not_a_500(): void
    {
        $this->get('/organizations/all?type[]=x&tag[]=y&search[]=z')->assertOk();
    }
}
