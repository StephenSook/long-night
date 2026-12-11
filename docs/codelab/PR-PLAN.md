# Submit the SLM codelab to QNX

## Put the article in the fork

Copy `docs/codelab/keep-a-qnx-service-alive-with-slm.md` from Long Night into a branch of your `qnx/codelabs` fork. Use this exact path.

```text
markdown/keep-a-qnx-service-alive-with-slm/keep-a-qnx-service-alive-with-slm.md
```

Target `qnx/codelabs:main`. Stage just this Markdown file. The preview and the catalog below are local checks. [QNX contribution guide](https://qnx.github.io/codelabs/codelab-to-create-codelab/)

## Self-check in Terminal

Use the QNX fork of Claat and Node 22. Run these commands from the root of the codelabs fork. [QNX Claat setup](https://qnx.github.io/codelabs/codelab-to-create-codelab/#2) · [QNX rendering commands](https://github.com/qnx/codelabs/blob/main/readme.md#rendering)

```sh
claat export -f html -o docs ./markdown/keep-a-qnx-service-alive-with-slm/keep-a-qnx-service-alive-with-slm.md &&
  node generate-codelabs.js &&
  node --test 'test/*.test.js'
```

Open `docs/keep-a-qnx-service-alive-with-slm/index.html`. Check the compile link, the red test table, and the green, red, and restored output blocks. Check that `docs/codelabs-list.js` lists the article with the correct date and level. Review the staged paths before committing.

## PR title

Add a codelab for QNX SLM service recovery

## PR body

This codelab shows how to start two services in order with QNX System Launch and Monitor. The reader stops the heartbeat and checks that SLM starts a new heartbeat while the reporter keeps running.

The reader runs the same test with the repair rule removed. The test must report that the heartbeat stayed down. Restoring the original config makes the test pass again.

The commands and output come from a recorded QNX 8.0 QEMU run. The lab uses a private SLM instance and checks the system instance during cleanup. [Recorded run and exit statuses](https://github.com/StephenSook/long-night/blob/88eb10d3985c23056f8907292fe30215905d5f75/docs/codelab/DRYRUN.md#recorded-run-2026-12-11) · [Article with the recorded output](https://github.com/StephenSook/long-night/blob/88eb10d3985c23056f8907292fe30215905d5f75/docs/codelab/keep-a-qnx-service-alive-with-slm.md#test-the-repair-rule)
