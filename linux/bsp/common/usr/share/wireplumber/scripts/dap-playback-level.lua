-- SPDX-License-Identifier: MIT
-- DAP needs the linear playback level as metadata. PipeWire applies the gain.
local key = "api.alsa.bind-ctl.DAP Playback Level"
local unity = 2 ^ 24
local pending
local last_serial, last_level

local function volume(node)
  local gain, channels, muted, level = 1, { 1 }, false, nil
  -- The converter and the ALSA device supply separate Props objects.
  for pod in node:iterate_params("Props") do
    local props = pod:parse().properties
    gain = props.volume or gain
    channels = props.channelVolumes or channels
    muted = muted or props.mute or props.softMute
    local params = props.params or {}
    for i = 1, #params, 2 do
      if params[i] == key then level = params[i + 1] end
    end
  end
  if muted then gain = 0 end
  local left = (channels[1] or 1) * gain
  local right = (channels[2] or channels[1] or 1) * gain
  return left, right, level
end

local function pregain(peak)
  -- The factory listener truncates linear volume to Q24, then dB to Q4.
  local q = math.floor(peak * unity)
  if q <= 5 then return -2080 end
  if q >= unity then return 0 end
  return math.ceil(320 * math.log(q / unity, 10))
end

local function update(nodes, links)
  local sink = nodes:lookup {
    Constraint { "media.class", "=", "Audio/Sink" },
    Constraint { "api.alsa.path", "=", "hw:Pro,3", type = "pw" },
  }
  if not sink then return end
  local left, right, current = volume(sink)
  if current == nil then return end

  local peak, seen = 0, {}
  for link in links:iterate {
    Constraint { "link.input.node", "=", sink["bound-id"] },
  } do
    local id = link.properties["link.output.node"]
    if id and not seen[id] then
      local stream = nodes:lookup {
        Constraint { "bound-id", "=", tonumber(id), type = "gobject" },
      }
      if stream and stream["state"] == "running" then
        local l, r = volume(stream)
        peak = math.max(peak, l * left, r * right)
        seen[id] = true
      end
    end
  end

  -- Prime a closed graph for the next stream. Mute preserves the last level.
  if not next(seen) then peak = math.max(left, right) end
  if peak <= 0 then return end
  local level = pregain(peak)
  local serial = sink.properties["object.serial"]
  if current == level then
    last_serial, last_level = nil, nil
    return
  end
  -- Writing Props also triggers a Props event, before the ALSA echo arrives.
  if serial == last_serial and level == last_level then return end
  last_serial, last_level = serial, level
  sink:set_param("Props", Pod.Object {
    "Spa:Pod:Object:Param:Props", "Props",
    params = Pod.Struct { key, Pod.Int(level) },
  })
end

SimpleEventHook {
  name = "node/dap-playback-level",
  interests = {
    EventInterest {
      Constraint { "event.type", "c", "node-added", "node-removed",
                   "node-state-changed", "link-added", "link-removed" },
    },
    EventInterest {
      Constraint { "event.type", "=", "node-params-changed" },
      Constraint { "event.subject.param-id", "=", "Props" },
    },
  },
  execute = function(event)
    if pending then return end
    local source = event:get_source()
    pending = Core.idle_add(function()
      pending = nil
      update(source:call("get-object-manager", "node"),
             source:call("get-object-manager", "link"))
      return false
    end)
  end,
}:register()
