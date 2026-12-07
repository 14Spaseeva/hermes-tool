"""Unit: reading `.hermes/pipeline.toml` (S8, ADRs 0009 and 0010). No git, no commands run."""

import unittest

from hermes.pipeline import ConfigError, Stage
from hermes.pipeline.config import load_config, parse_timeout


def config(body: str, schema: str = "schema = 1\n"):
    return load_config(schema + body)


class Valid(unittest.TestCase):
    def test_a_command_step(self):
        found = config('''
[[step]]
name = "test"
stage = "verify"
run = "make test"
''')
        [step] = found.steps
        self.assertEqual((step.name, step.stage, step.run), ("test", Stage.VERIFY, "make test"))
        self.assertEqual((step.preview, step.when, step.irreversible, step.always), (None, (), False, False))

    def test_every_key(self):
        found = config('''
[defaults]
shell = "sh"
timeout = "2m"

[[step]]
name = "deploy"
stage = "publish"
after = "tag-check"
run = "./deploy.sh {version}"
preview = "./deploy.sh --dry-run {version}"
when = { component = ["web"] }
irreversible = true
always = true
timeout = "20m"

[[step]]
name = "tag-check"
stage = "publish"
run = "true"
''')
        deploy = found.steps[0]
        self.assertEqual(found.shell, "sh")
        self.assertEqual(deploy.when, ("web",))
        self.assertEqual((deploy.irreversible, deploy.always, deploy.timeout), (True, True, 1200.0))
        self.assertEqual(found.steps[1].timeout, 120.0)  # the default

    def test_a_uses_step(self):
        found = config('''
[[step]]
name = "push"
stage = "publish"
uses = "hermes/push-tag"
with = { remote = "origin", branch = true, depth = 3 }
''')
        [step] = found.steps
        self.assertEqual((step.uses, step.run), ("hermes/push-tag", None))
        self.assertEqual(step.settings, {"remote": "origin", "branch": True, "depth": 3})

    def test_a_switched_off_uses_step_is_left_out(self):
        found = config('[[step]]\nname = "s"\nstage = "publish"\nuses = "acme/sbom"\nenabled = false\n')
        self.assertEqual(found.steps, [])

    def test_no_steps_is_fine(self):
        self.assertEqual(config("").steps, [])

    def test_configuring_a_default_step(self):
        found = config('''
[[step]]
name = "check-identity"
enabled = false

[[step]]
name = "plan"
stage = "plan"
''')
        self.assertEqual(found.overrides["check-identity"].enabled, False)
        self.assertEqual(found.overrides["plan"].enabled, True)
        self.assertEqual(found.steps, [])

    def test_placeholders(self):
        config('''
[[step]]
name = "a"
stage = "publish"
run = "echo {component} {version} {tag} {head}"

[[step]]
name = "b"
stage = "notify"
run = "echo {steps.a.url}"

[[step]]
name = "alert"
stage = "on-failure"
run = "echo {failed_step}"
''')

    def test_shell_braces_and_variables_are_not_placeholders(self):
        config('''
[[step]]
name = "a"
stage = "verify"
run = 'test -f x || { echo "no" >&2; exit 1; }; echo ${home} ${HOME} {tag}'
''')

    def test_disabled_step_is_dropped(self):
        found = config('''
[[step]]
name = "x"
stage = "verify"
run = "true"
enabled = false
''')
        self.assertEqual(found.steps, [])


class Invalid(unittest.TestCase):
    def assertRefused(self, text, *words):
        with self.assertRaises(ConfigError) as caught:
            load_config(text)
        for word in words:
            self.assertIn(word, str(caught.exception))

    def test_not_toml(self):
        self.assertRefused("schema = ", "TOML")

    def test_schema(self):
        self.assertRefused("", "schema")
        self.assertRefused("schema = 2", "schema", "2")

    def test_unknown_keys_are_named(self):
        self.assertRefused("schema = 1\nstep_typo = 1", "step_typo")
        self.assertRefused('schema = 1\n[defaults]\nshel = "sh"', "shel")
        self.assertRefused('schema = 1\n[[step]]\nname = "a"\nstage = "verify"\nrun = "x"\nrunn = "y"', "runn")

    def test_step_shape(self):
        cases = {
            "name": '[[step]]\nstage = "verify"\nrun = "x"',
            "stage": '[[step]]\nname = "a"\nrun = "x"',
            "deploy": '[[step]]\nname = "a"\nstage = "deploy"\nrun = "x"',
            "run": '[[step]]\nname = "a"\nstage = "verify"',
            "both": '[[step]]\nname = "a"\nstage = "verify"\nrun = "x"\nuses = "hermes/push-tag"',
            "unique": '[[step]]\nname = "a"\nstage = "verify"\nrun = "x"\n[[step]]\nname = "a"\nstage = "tag"\nrun = "y"',
            "component": '[[step]]\nname = "a"\nstage = "verify"\nrun = "x"\nwhen = { branch = "main" }',
            "timeout": '[[step]]\nname = "a"\nstage = "verify"\nrun = "x"\ntimeout = "soon"',
        }
        for word, body in cases.items():
            with self.subTest(word):
                self.assertRefused("schema = 1\n" + body, word)

    def test_uses_and_with(self):
        base = 'schema = 1\n[[step]]\nname = "p"\nstage = "publish"\n'
        cases = {
            "only goes with `uses`": 'run = "x"\nwith = { a = "b" }',
            "`with` must be a table": 'uses = "hermes/push-tag"\nwith = "origin"',
            "<owner>/<name>": 'uses = "push-tag"',
            "`preview` only goes with `run`": 'uses = "hermes/push-tag"\npreview = "x"',
            "versoin": 'uses = "hermes/push-tag"\nwith = { remote = "{versoin}" }',
            "with.remote": 'uses = "hermes/push-tag"\nwith = { remote = [1] }',
        }
        for words, body in cases.items():
            with self.subTest(words):
                self.assertRefused(base + body, words)

    def test_default_steps_the_rules_depend_on_cant_be_switched_off(self):
        for name in ("check-shallow", "check-tree", "plan", "tag"):
            with self.subTest(name):
                self.assertRefused(f'schema = 1\n[[step]]\nname = "{name}"\nenabled = false', name)

    def test_a_default_step_has_no_timeout(self):
        # Default steps run inside hermes; a timeout on them would be a promise it can't keep.
        self.assertRefused('schema = 1\n[[step]]\nname = "plan"\ntimeout = "5s"', "plan", "timeout")

    def test_a_default_step_cant_be_replaced_or_moved(self):
        self.assertRefused('schema = 1\n[[step]]\nname = "tag"\nstage = "tag"\nrun = "git tag x"', "tag")
        self.assertRefused('schema = 1\n[[step]]\nname = "plan"\nstage = "verify"', "plan", "plan")

    def test_unknown_placeholders(self):
        base = 'schema = 1\n[[step]]\nname = "a"\nstage = "notify"\nrun = "{}"\n'
        self.assertRefused(base.replace("{}", "echo {versoin}"), "versoin")
        self.assertRefused(base.replace("{}", "echo {steps.nope.url}"), "nope")
        self.assertRefused(base.replace("{}", "echo {failed_step}"), "failed_step", "on-failure")


class Timeouts(unittest.TestCase):
    def test_units(self):
        for text, seconds in (("30s", 30), ("10m", 600), ("1h", 3600), ("90", 90)):
            with self.subTest(text):
                self.assertEqual(parse_timeout(text), seconds)

    def test_bad(self):
        for text in ("", "soon", "-1m", "0", "1.5d"):
            with self.subTest(text):
                with self.assertRaises(ConfigError):
                    parse_timeout(text)


if __name__ == "__main__":
    unittest.main()
