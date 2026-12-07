"""Unit: the repository's web page, from its `origin` URL, for the UI's header (no git)."""

import unittest

from hermes.pipeline.views import commit_url, web_url


class WebUrl(unittest.TestCase):
    def test_remote_forms(self):
        for remote, page in (
            ("git@github.com:14Spaseeva/fixture-pipeline.git", "https://github.com/14Spaseeva/fixture-pipeline"),
            ("https://github.com/14Spaseeva/hermes-tool.git", "https://github.com/14Spaseeva/hermes-tool"),
            ("https://github.com/14Spaseeva/hermes-tool", "https://github.com/14Spaseeva/hermes-tool"),
            ("ssh://git@gitlab.example.com:2222/group/sub/repo.git", "https://gitlab.example.com/group/sub/repo"),
            ("http://git.example.com/team/repo.git", "http://git.example.com/team/repo"),
        ):
            with self.subTest(remote):
                self.assertEqual(web_url(remote), page)

    def test_credentials_never_reach_the_page(self):
        self.assertEqual(web_url("https://x-access-token:ghp_secret@github.com/acme/repo.git"),
                         "https://github.com/acme/repo")

    def test_no_page_for_local_or_missing_remotes(self):
        for remote in (None, "", "/tmp/hermes-staging/origin.git", "file:///srv/repo.git", "C:/repos/x.git",
                       "../fixture"):
            with self.subTest(remote):
                self.assertIsNone(web_url(remote))


class CommitUrl(unittest.TestCase):
    """The page fills `{hash}` in; each host has its own path."""

    def test_hosts(self):
        for page, template in (
            ("https://github.com/acme/repo", "https://github.com/acme/repo/commit/{hash}"),
            ("https://gitlab.com/group/sub/repo", "https://gitlab.com/group/sub/repo/-/commit/{hash}"),
            ("https://bitbucket.org/team/repo", "https://bitbucket.org/team/repo/commits/{hash}"),
            ("https://git.example.com/team/repo", "https://git.example.com/team/repo/commit/{hash}"),
        ):
            with self.subTest(page):
                self.assertEqual(commit_url(page), template)

    def test_no_page_no_links(self):
        self.assertIsNone(commit_url(None))
