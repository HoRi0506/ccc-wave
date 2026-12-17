"""Portable CCC commands, available from the installed skill helper and CLI."""
import os
import sys
import json
from pathlib import Path
import subprocess
from plan import load, require


def private(folder):
    require(folder.is_absolute() and folder == folder.resolve() and folder.is_dir()
            and folder.stat().st_uid == os.getuid() and folder.stat().st_mode & 0o077 == 0,
            'use a private absolute run directory')


def dispatch(args, *, watch_id=None):
    import flow
    action, *tail = args
    extend = action in ('extend-assigned','queue-assigned','resume-assigned')
    assigned = extend or action in ('ready-assigned','run-assigned','replan-assigned','replan-ready-assigned')
    table = None
    if assigned:
        require(len(tail)==4,'expected PLAN TABLE SHA RUN')
        action = action[:-len('-assigned')]
        table = (load(Path(tail[1])),tail[2])
        tail = [tail[0],tail[3]]
    revised = action in ('replan', 'replan-ready')
    if (extend or revised or action in ('ready','run')) and len(tail) == 2:
        plan = load(Path(tail[0]))
        folder = Path(tail[1])
        if revised:
            private(folder)
            from recovery import inspect_run
            _, _, target = inspect_run(folder)
            private(target.parent)
        else:
            private(folder.parent)
        if plan.get('mode') == 'code':
            from session_scope import binding
            binding(plan,folder)
            require(not folder.is_relative_to(Path(plan['root']).resolve()), 'run outside project')
        if extend:
            private(folder)
        elif not revised:
            folder.mkdir(mode=0o700)
        approval = flow.ready(plan, folder, revised=revised, assignment=table, extend=extend,
                              enqueue=action in ('queue','resume'), resume_queue=action=='resume',
                              watch_id=watch_id)
        if revised or extend:
            folder = Path(approval['run'])
        if action in ('ready', 'replan-ready'):
            return approval
        result = dict(flow.go(folder, approval['head']), head=approval['head'])
        if revised or extend:
            result['run'] = str(folder)
        return result
    folder = Path(tail[0])
    private(folder)
    if action == 'apply-trusted' and len(tail) == 3:
        from apply_verified import apply
        return apply(folder, tail[1], tail[2])
    if action == 'resources' and len(tail)==1:
        from run_resources import report
        return report(folder)
    if action == 'recover-combined' and len(tail) in (1, 3):
        from combined_watch import recover
        return recover(folder, *tail[1:])
    if action == 'review-addition' and len(tail) == 3:
        from review_gap import review
        return review(folder, tail[1], tail[2])
    if action == 'resume-addition' and len(tail) == 2:
        from addition_resume import resume
        return resume(folder, tail[1])
    if action == 'next-assigned' and len(tail) == 2:
        from queue_handoff import dispatch_next
        return dispatch_next(folder, tail[1])
    if action == 'recover-assigned' and len(tail) == 2:
        from auto_recovery import resume
        return resume(folder, tail[1])
    if action == 'queue-clean-preview' and len(tail) == 1:
        from queue_cleanup import cleanup
        return cleanup(folder)
    if action == 'queue-clean' and len(tail) == 2:
        from queue_cleanup import cleanup
        return cleanup(folder, tail[1])
    if action == 'status' and len(tail)==1:
        from run_events import snapshot
        result = snapshot(folder)
        if os.path.lexists(folder/'combined.json'):
            from combined_watch import status as combined_status
            result['combined'] = combined_status(folder)
        if os.path.lexists(folder/'extensions.json'):
            from extensions import status
            from queue_lease import overview
            result.update(additions=status(folder), **overview(folder))
            if result['runner'] == 'interrupted' and not result['children_remaining']:
                from recovery import addition_hold
                hold = addition_hold(folder)
                if hold:
                    result['addition_hold'] = hold
        return result
    if action == 'withdraw' and len(tail)==2:
        from addition_queue import cancel
        return cancel(folder,tail[1])
    if action == 'await-runner' and len(tail)==1:
        from run_events import await_runner
        return await_runner(folder)
    if action == 'await-change' and len(tail)==2:
        from run_events import change
        return change(folder,int(tail[1]))
    if action == 'sync' and len(tail) == 1:
        from completion import sync
        return sync(folder, flow.finish)
    if action == 'await-children' and len(tail)==1:
        from child_watch import await_children
        return await_children(folder)
    if action == 'recover' and len(tail) == 1:
        from recovery import recover
        return recover(folder)
    if action == 'go' and len(tail) == 2:
        return flow.go(folder, tail[1])
    if action == 'preview-additions' and len(tail)==2:
        from combined_checks import preview
        return preview(folder, tail[1])
    if action in ('test-additions-trusted', 'finish-additions-trusted') and len(tail)==3:
        from combined_checks import run, finish_set
        execute = run if action == 'test-additions-trusted' else finish_set
        return execute(folder, *tail[1:])
    if action == 'test-trusted' and len(tail) == 3:
        return flow.integrate(folder, *tail[1:])
    if action == 'finish-trusted' and len(tail) == 3:
        from trusted_finish import run
        return run(folder, *tail[1:])
    if action == 'finish' and len(tail) == 4:
        return flow.finish(folder, *tail[1:])
    raise ValueError('invalid arguments')


def _main(args):
    from plan_feedback import PlanRevision
    os.umask(0o077)
    if not args or args[0] in ('--help','help'):
        print('wave commit-subject TYPE SUMMARY | check-commit SUBJECT | extend-assigned/watch-assigned/queue-assigned/resume-assigned PLAN TABLE SHA PARENT_RUN | withdraw RUN TICKET | await-runner RUN')
        print('wave agent-skills | preview-map ROOT BYTES FILE... -- CANDIDATE... | resolve-docs OWNER/REPO | preview-context ROOT FILE... -- CANDIDATE... | preview-symbol ROOT FILE LINE COLUMN -- CANDIDATE... | preview-graph JSON | preview-grouping PLAN | policy | ready-assigned/run-assigned PLAN TABLE SHA RUN | roles [ID] | assign PLAN | check-assign PLAN TABLE SHA | scan ROOT | query ROOT FILE OP LINE COLUMN | checks ROOT FILE... | '
              'merge LEVEL JSON... | ready/run PLAN NEW_RUN | go RUN HEAD | '
              'check-recovery ROOT ID:REV | discover ROOT [ID:REV] | resources RUN | recover-combined RUN [HEAD SHA] | archive-batch DIR RUN... | archive-compact DIR RUN... | archive-list RUN... | archive-preview RUN DAYS | archive-copy RUN DAYS SNAPSHOT NEW_FILE | archive-restore FILE SHA256 NEW_DIR | '
              'watch-go RUN HEAD | next-assigned RUN HEAD | resume-addition RUN HEAD | review-addition RUN HEAD CANDIDATE_HASH | recover-assigned RUN HEAD | queue-clean-preview RUN | queue-clean RUN SHA | status RUN | await-change RUN SEQ | sync RUN | await-children RUN | recover RUN | replan-ready/replan PLAN PREVIOUS_RUN | '
              'finish-trusted RUN HEAD RESULT_HASH | test-trusted RUN HEAD RESULT_HASH | preview-additions RUN HEAD | test-additions-trusted RUN HEAD SHA | finish-additions-trusted RUN HEAD SHA | watch-finish-additions-trusted RUN HEAD SHA | finish RUN HEAD RESULT_HASH clear/anchor')
        return 0
    direct = {'scan':'language','query':'language','checks':'checks','merge':'research'}
    if args[0] in direct:
        script = Path(__file__).with_name(direct[args[0]]+'.py')
        return subprocess.call([sys.executable,'-EsB',str(script),
                               *(args[1:] if args[0]=='checks' else args)])
    try:
        if args == ['agent-skills']:
            from agent_skills import catalog
            print(json.dumps({name: row[0] for name, row in catalog().items()}))
            return 0
        if args[0] == 'preview-map':
            from repo_map import command
            print(json.dumps(command(args[1:])))
            return 0
        if args[0] == 'preview-symbol':
            from symbol_preview import command
            print(json.dumps(command(args[1:])))
            return 0
        if args[0] == 'preview-context':
            from context_preview import command
            print(json.dumps(command(args[1:])))
            return 0
        if args[0] == 'check-recovery':
            from discovery import check_selected
            require(len(args) == 3, 'expected project root and request:revision')
            print(json.dumps(check_selected(*args[1:])))
            return 0
        if args[0] == 'discover':
            from discovery import discover
            require(len(args) in (2, 3), 'expected project root and optional request:revision')
            print(json.dumps(discover(*args[1:])))
            return 0
        if args[0].startswith('archive-'):
            from run_archive import command
            print(json.dumps(command(args)))
            return 0
        if args[0] in ('commit-subject', 'check-commit'):
            from commit_subject import compose, validate
            if args[0] == 'commit-subject':
                require(len(args) == 3, 'expected type and summary')
                subject = compose(args[1], args[2])
            else:
                require(len(args) == 2, 'expected one commit subject')
                subject = validate(args[1])
            print(json.dumps(dict(subject=subject, model_calls=0), ensure_ascii=False))
            return 0
        if args[0] == 'resolve-docs':
            from github_docs import resolve
            from public_search import _read
            require(len(args) == 2, 'expected public owner/repo')
            print(json.dumps(resolve(args[1], _read)))
            return 0
        if args[0] == 'preview-grouping':
            from grouping import preview
            require(len(args) == 2, 'expected a code plan')
            print(json.dumps(preview(load(Path(args[1])))))
            return 0
        if args[0] == 'preview-graph':
            from graph_preview import preview
            require(len(args) == 2, 'expected a task list file')
            print(json.dumps(preview(load(Path(args[1])))))
            return 0
        if args==['focus']:
            import focus_link
            print(json.dumps(focus_link.current()))
            return 0
        if args[0] in ('policy','roles','assign','check-assign'):
            from assignment import command
            print(json.dumps(command(args),ensure_ascii=False))
            return 0
        if args[0] in ('status','await-change','await-runner','resources'):
            print(json.dumps(dispatch(args)))
            return 0
        if args[0] == 'watch-finish-additions-trusted':
            from combined_watch import supervise
            return supervise(args[1:])
        if args[0] == 'watch-go':
            from auto_recovery import supervise
            return supervise(args[1:])
        if args[0] == 'watch-assigned':
            from queue_watch import supervise
            return supervise(args[1:])
        from ccc_preview import connect_viewer
        connect_viewer()
        watch_id = os.environ.pop('CCC_QUEUE_WATCH', None) if args[0]=='queue-assigned' else None
        result = dispatch(args, watch_id=watch_id)
        if args[0] in ('finish','finish-trusted'):
            from auto_archive import after
            after(args[0], args[1], result)
        print(json.dumps(result, ensure_ascii=False))
        if args[0] in ('recover-assigned', 'recover-combined', 'finish-additions-trusted', 'test-additions-trusted') and result.get('state') in ('anchor', 'sinking'):
            return 1
        return 0
    except PlanRevision as exc:
        print(json.dumps(exc.response, ensure_ascii=False))
        return 1
    except BlockingIOError:
        print(json.dumps(dict(state='anchor', reason='runner busy; inspect status')))
        return 1
    except FileExistsError:
        print(json.dumps(dict(state='anchor', reason='stage already reserved; inspect existing run')))
        return 1
    except Exception as exc:
        reason = str(exc)[:140] if type(exc).__name__ in ('EvidenceError','ValueError') else type(exc).__name__
        print(json.dumps(dict(state='anchor', reason=reason)))
        return 1


def main(args):
    def emit_notice():
        import delegation_guard
        import delegation_rules

        print(json.dumps(delegation_guard.route("anchor")), file=sys.stderr)
        print(delegation_rules.notice(), file=sys.stderr)

    try:
        code = _main(args)
    except Exception:
        emit_notice()
        raise

    if code != 0:
        emit_notice()
    return code
