// SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
// SPDX-License-Identifier: GPL-3.0-or-later
//
// Stopping a transfer from the view models, at every stage, with a fake
// repository in place of the Rust bridge.
import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:totaldrop/src/rust/api/transfer.dart';
import 'package:totaldrop/ui/receive/receive_view_model.dart';
import 'package:totaldrop/ui/send/send_view_model.dart';

import 'fakes.dart';

void main() {
  group('send', () {
    test(
      'stopping while preparing stops the core and drops the late session',
      () async {
        final repo = FakeRepository();
        final vm = SendViewModel(repository: repo);
        vm.addFakeFileForTest('a.txt');
        unawaited(vm.start());
        expect(vm.stage, SendStage.preparing);
        vm.reset();
        expect(repo.stoppers.single.stopped, isTrue);
        final late = FakeSession();
        repo.prepared.complete(late);
        await pumpEventQueue();
        expect(vm.stage, SendStage.picking);
        expect(vm.code, isNull);
        expect(
          late.disposed,
          isTrue,
          reason: 'the reserved code is released at once',
        );
      },
    );

    test(
      'a new send after a reset uses a new stopper and ignores the old one',
      () async {
        final repo = FakeRepository();
        final vm = SendViewModel(repository: repo);
        vm.addFakeFileForTest('a.txt');
        unawaited(vm.start());
        final first = repo.prepared;
        vm.reset();
        vm.addFakeFileForTest('b.txt');
        repo.prepared = Completer();
        unawaited(vm.start());
        first.complete(FakeSession());
        await pumpEventQueue();
        expect(
          vm.stage,
          SendStage.preparing,
          reason: 'the old result changes nothing',
        );
        repo.prepared.complete(FakeSession());
        await pumpEventQueue();
        expect(vm.stage, SendStage.waiting);
        expect(repo.stoppers, hasLength(2));
        expect(repo.stoppers.first.stopped, isTrue);
        expect(repo.stoppers.last.stopped, isFalse);
      },
    );

    test('stopping while waiting or transferring stops the core', () async {
      final repo = FakeRepository();
      final vm = SendViewModel(repository: repo);
      vm.addFakeFileForTest('a.txt');
      unawaited(vm.start());
      repo.prepared.complete(FakeSession());
      await pumpEventQueue();
      repo.events.add(event(EventKind.connected));
      await pumpEventQueue();
      expect(vm.stage, SendStage.connected);
      repo.events.add(event(EventKind.progress));
      await pumpEventQueue();
      expect(vm.stage, SendStage.transferring);
      vm.cancel();
      vm.cancel(); // twice is fine
      expect(repo.stoppers.single.stopped, isTrue);
    });
  });

  group('receive', () {
    test(
      'stopping while connecting declines an offer that arrives late',
      () async {
        final repo = FakeRepository();
        final vm = ReceiveViewModel(repository: repo);
        vm.setInput('7-harbor-rocket');
        unawaited(vm.connect());
        expect(vm.stage, ReceiveStage.connecting);
        vm.reset();
        expect(repo.stoppers.single.stopped, isTrue);
        final late = FakeOffer();
        repo.connected.complete(late);
        await pumpEventQueue();
        expect(vm.stage, ReceiveStage.entering);
        expect(vm.offer, isNull);
        expect(repo.declined, [late]);
      },
    );

    test('accepting uses the same stopper as connecting', () async {
      final repo = FakeRepository();
      final vm = ReceiveViewModel(repository: repo);
      vm.setInput('7-harbor-rocket');
      unawaited(vm.connect());
      repo.connected.complete(FakeOffer());
      await pumpEventQueue();
      expect(vm.stage, ReceiveStage.offered);
      await vm.accept();
      expect(vm.stage, ReceiveStage.transferring);
      vm.cancel();
      expect(repo.stoppers.single.stopped, isTrue);
    });

    test('closing the screen on an offer declines it', () async {
      final repo = FakeRepository();
      final vm = ReceiveViewModel(repository: repo);
      vm.setInput('7-harbor-rocket');
      unawaited(vm.connect());
      final offer = FakeOffer();
      repo.connected.complete(offer);
      await pumpEventQueue();
      vm.dispose();
      await pumpEventQueue();
      expect(repo.declined, [offer]);
    });

    test('stale event after reset does not mutate receive state', () async {
      final controller = StreamController<TransferEvent>();
      final lateStream = _DeferredCancelStream<TransferEvent>(
        controller.stream,
      );
      final repo = _LateAcceptRepository(lateStream);
      final vm = ReceiveViewModel(repository: repo);
      vm.setInput('7-harbor-rocket');
      unawaited(vm.connect());
      repo.connected.complete(FakeOffer());
      await pumpEventQueue();
      await vm.accept();
      vm.reset();
      expect(lateStream.cancelled, isTrue);
      // Deliver directly to the original listener after reset() cancelled
      // _sub, exercising ReceiveViewModel._onEvent's generation guard.
      lateStream.emitAfterCancel(
        TransferEvent(
          kind: EventKind.progress,
          words: const [],
          done: 5,
          total: 10,
          summary: null,
          error: null,
        ),
      );
      await pumpEventQueue();
      expect(vm.stage, ReceiveStage.entering);
      expect(vm.done, 0);
      expect(vm.total, 0);
      await lateStream.close();
      await controller.close();
    });
  });
}

class _LateAcceptRepository extends FakeRepository {
  _LateAcceptRepository(this.lateStream);
  final Stream<TransferEvent> lateStream;

  @override
  Stream<TransferEvent> accept(
    Offer offer,
    String destination,
    Stopper stopper,
  ) {
    accepted.add('files');
    return lateStream;
  }
}

class _DeferredCancelStream<T> extends Stream<T> {
  _DeferredCancelStream(this._inner);
  final Stream<T> _inner;
  bool cancelled = false;
  void Function(T event)? _onData;
  _DeferredCancelSubscription<T>? _subscription;

  void emitAfterCancel(T value) => _onData?.call(value);

  Future<void> close() async {
    await _subscription?.close();
    _subscription = null;
  }

  @override
  StreamSubscription<T> listen(
    void Function(T event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    _onData = onData;
    final sub = _inner.listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
    final wrapped = _DeferredCancelSubscription<T>(
      sub,
      () => cancelled = true,
    );
    _subscription = wrapped;
    return wrapped;
  }
}

class _DeferredCancelSubscription<T> implements StreamSubscription<T> {
  _DeferredCancelSubscription(this._inner, this._onCancel);
  final StreamSubscription<T> _inner;
  final void Function() _onCancel;

  @override
  Future<void> cancel() async {
    _onCancel();
  }

  Future<void> close() => _inner.cancel();

  @override
  bool get isPaused => _inner.isPaused;
  @override
  void onData(void Function(T data)? handleData) => _inner.onData(handleData);
  @override
  void onDone(void Function()? handleDone) => _inner.onDone(handleDone);
  @override
  void onError(Function? handleError) => _inner.onError(handleError);
  @override
  void pause([Future<void>? resumeSignal]) => _inner.pause(resumeSignal);
  @override
  void resume() => _inner.resume();
  @override
  Future<E> asFuture<E>([E? futureValue]) => _inner.asFuture<E>(futureValue);
}
