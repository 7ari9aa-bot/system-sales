import { describe, expect, it } from 'vitest';
import { BLOG_POSTS, BLOG_INDEX } from './blog-content';
import { SOLUTIONS, SOLUTIONS_INDEX } from './solutions-content';
import { BLOG_META, BLOG_INDEX as META_BLOG_INDEX, SOLUTIONS_META, SOLUTIONS_INDEX as META_SOLUTIONS_INDEX } from './public-meta';

describe('public-meta mirrors the full content modules', () => {
  it('blog titles/descriptions match every post', () => {
    expect(Object.keys(BLOG_META).sort()).toEqual(Object.keys(BLOG_POSTS).sort());
    for (const [slug, post] of Object.entries(BLOG_POSTS)) {
      expect(BLOG_META[slug]).toEqual({ title: post.title, description: post.description });
    }
    expect(META_BLOG_INDEX).toEqual(BLOG_INDEX);
  });
  it('solutions titles/descriptions/kickers match', () => {
    expect(Object.keys(SOLUTIONS_META).sort()).toEqual(Object.keys(SOLUTIONS).sort());
    for (const [slug, page] of Object.entries(SOLUTIONS)) {
      expect(SOLUTIONS_META[slug]).toEqual({ title: page.title, description: page.description, kicker: page.kicker });
    }
    expect(META_SOLUTIONS_INDEX).toEqual(SOLUTIONS_INDEX);
  });
});
