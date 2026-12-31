part of 'video_page.dart';

/// The small window of a video that goes on while the user looks around in the app. It lies over every page: touch it to
/// go back to the whole screen, drag it out of the way. It is above the app's pages, so it can show no tooltips.
class MiniVideo extends StatefulWidget {
  const MiniVideo({super.key});
  @override
  State<MiniVideo> createState() => _MiniVideoState();
}

class _MiniVideoState extends State<MiniVideo> {
  Offset? _at; // where the user dragged it, for as long as the app runs

  void _grow(VideoSession v) {
    v._show(true);
    // after this frame, for the same reason as the other way round
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!v._gone) appNavigator.currentState?.push(VideoPage.route(v));
    });
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(
        valueListenable: openVideo,
        builder: (context, v, _) => v == null
            ? const SizedBox()
            : ListenableBuilder(listenable: v, builder: (context, _) => v.small ? _window(context, v) : const SizedBox()),
      );

  Widget _window(BuildContext context, VideoSession v) {
    final screen = MediaQuery.sizeOf(context), edge = MediaQuery.viewPaddingOf(context), keys = MediaQuery.viewInsetsOf(context).bottom;
    final c = Theme.of(context).colorScheme;
    final width = (screen.shortestSide * .56).clamp(180.0, 300.0), height = width * 9 / 16 + 46;
    final least = Offset(8, edge.top + 8);
    final most = Offset(screen.width - width - 8, screen.height - height - 8 - (keys > edge.bottom ? keys : edge.bottom));
    Offset inside(Offset o) => Offset(o.dx.clamp(least.dx, most.dx), o.dy.clamp(least.dy, most.dy < least.dy ? least.dy : most.dy));
    final at = inside(_at ?? Offset(most.dx, most.dy - 152)); // above the sections and the song that plays
    Widget button(String what, IconData icon, VoidCallback go) => Semantics(
        label: what, button: true, child: IconButton(iconSize: 22, constraints: const BoxConstraints.tightFor(width: 44, height: 44), padding: EdgeInsets.zero, icon: Icon(icon), onPressed: go));
    final state = v._player.state;
    return Positioned(
      left: at.dx,
      top: at.dy,
      width: width,
      height: height,
      child: GestureDetector(
        onTap: () => _grow(v),
        onPanUpdate: (d) => setState(() => _at = inside((_at ?? at) + d.delta)),
        child: Material(
          elevation: 8,
          color: c.surfaceContainerHigh,
          clipBehavior: Clip.antiAlias,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12), side: BorderSide(color: c.outline)),
          child: Column(children: [
            Expanded(
              child: Stack(fit: StackFit.expand, children: [
                IgnorePointer(
                    child: Video(
                        controller: v._video, controls: NoVideoControls, fill: Colors.black,
                        subtitleViewConfiguration: const SubtitleViewConfiguration(visible: false))),
                if (v._trouble.isNotEmpty)
                  const Icon(Icons.error_outline, color: Colors.white)
                else if (!v._started)
                  const Center(child: SizedBox.square(dimension: 24, child: CircularProgressIndicator(strokeWidth: 3))),
              ]),
            ),
            StreamBuilder(
              stream: v._player.stream.position,
              builder: (_, _) => LinearProgressIndicator(
                  minHeight: 2, backgroundColor: c.outline, color: c.primary,
                  value: state.duration > Duration.zero ? (v._last.inMilliseconds / v._player.state.duration.inMilliseconds.clamp(1, 1 << 40)).clamp(0, 1) : 0),
            ),
            SizedBox(
              height: 44,
              child: Row(children: [
                button(v.playing ? 'Pause' : 'Play', v.playing ? Icons.pause : Icons.play_arrow, v._player.playOrPause),
                Expanded(child: Text(v._trouble.isEmpty ? v.show.title : v._trouble, maxLines: 1, overflow: TextOverflow.ellipsis, style: Theme.of(context).textTheme.bodySmall)),
                button('Close the video', Icons.close, v.close),
              ]),
            ),
          ]),
        ),
      ),
    );
  }
}
