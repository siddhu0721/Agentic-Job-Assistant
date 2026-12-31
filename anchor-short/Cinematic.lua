-- Cinematic timeline engine for "Anchor — The Weight of Promises"
-- LocalScript in StarterPlayer.StarterPlayerScripts.Cinematic
-- Workspace attributes: CineStartAt (0), Countdown (5), ShowCaptions (true), CineSpeed (1), Snowfall (false)

local Players = game:GetService("Players")
local RunService = game:GetService("RunService")
local Lighting = game:GetService("Lighting")
local StarterGui = game:GetService("StarterGui")
local ContentProvider = game:GetService("ContentProvider")
local Debris = game:GetService("Debris")

local player = Players.LocalPlayer
local cam = workspace.CurrentCamera
local SPEED = workspace:GetAttribute("CineSpeed") or 1
local START_AT = workspace:GetAttribute("CineStartAt") or 0
local SHOW_CAPS = workspace:GetAttribute("ShowCaptions"); if SHOW_CAPS == nil then SHOW_CAPS = true end
local COUNTDOWN = workspace:GetAttribute("Countdown") or 5
local END_T = 46.8

local Kit = require(game.ReplicatedStorage:WaitForChild("CastKit"))
local castF = workspace:WaitForChild("Cast")
local world = workspace:WaitForChild("World")
local C = {}
for _, n in ipairs({"Noah", "Cole", "Dad", "Kid1", "Kid2", "Townsfolk"}) do
	local m = castF:WaitForChild(n)
	m:WaitForChild("Humanoid")
	m:WaitForChild("HumanoidRootPart")
	m:WaitForChild("FaceHead")
	C[n] = m
end

pcall(function() StarterGui:SetCoreGuiEnabled(Enum.CoreGuiType.All, false) end)
local char = player.Character or player.CharacterAdded:Wait()
char:WaitForChild("HumanoidRootPart").Anchored = true
char:PivotTo(CFrame.new(0, -400, 400))

----------------------------------------------------------------- helpers
local function clamp01(x) return math.clamp(x, 0, 1) end
local function smooth(x) x = clamp01(x) return x * x * (3 - 2 * x) end
local function easeOut(x) x = clamp01(x) return 1 - (1 - x) ^ 3 end
local function easeIn(x) x = clamp01(x) return x * x * x end
local function backOut(x) x = clamp01(x) local c = 1.70158 return 1 + (c + 1) * (x - 1) ^ 3 + c * (x - 1) ^ 2 end
local function lerp(a, b, u) return a + (b - a) * u end
local function V(x, y, z) return Vector3.new(x, y, z) end
local function look(from, at) return CFrame.lookAt(from, at) end
local function nz(s) return math.noise(s, 0.37, 0.91) end
local function shake(cf, amp, t, f) f = f or 22 return cf * CFrame.new(nz(t * f) * amp, nz(t * f + 40) * amp, 0) * CFrame.Angles(0, 0, nz(t * f + 80) * amp * 0.05) end
local function camPath(p0, p1, a0, a1, u) return look(p0:Lerp(p1, u), a0:Lerp(a1, u)) end

local rpG = RaycastParams.new(); rpG.FilterType = Enum.RaycastFilterType.Include
local walk = {workspace.Terrain}
for _, d in ipairs(world:GetDescendants()) do if d:GetAttribute("Walkable") then table.insert(walk, d) end end
rpG.FilterDescendantsInstances = walk
local function groundAt(x, z) local r = workspace:Raycast(V(x, 80, z), V(0, -200, 0), rpG) return r and r.Position.Y or 2.0 end

local HIP = {}
for n, m in pairs(C) do
	local h = m:WaitForChild("Humanoid")
	local hrp = m:WaitForChild("HumanoidRootPart")
	HIP[n] = h.HipHeight + hrp.Size.Y / 2
end
local function yawTo(x, z, tx, tz) return math.deg(math.atan2(-(tx - x), -(tz - z))) end
local function put(n, x, z, yaw, y, extra)
	y = y or (groundAt(x, z) + HIP[n])
	C[n]:PivotTo(CFrame.new(x, y, z) * CFrame.Angles(0, math.rad(yaw or 0), 0) * (extra or CFrame.new()))
end
local function headPos(n) return C[n].FaceHead.Position end
local function face(n, f) Kit.setFace(C[n], f) end

----------------------------------------------------------------- animation
local ANIM = {
	idle = "rbxassetid://507766388",
	run = "rbxassetid://913376220",
	walk = "rbxassetid://913402848",
	jump = "rbxassetid://507765000",
	fall = "rbxassetid://507767968",
	sit = "rbxassetid://2506281703",
	cheer = "rbxassetid://507770677",
	point = "rbxassetid://507770453",
	wave = "rbxassetid://507770239",
	laughPoint = "rbxassetid://132550450596617",
	floatPanic = "rbxassetid://96834795778042",
	clingBrace = "rbxassetid://102955273078490",
	heroLeap = "rbxassetid://105002743393445",
}
local NOLOOP = {jump = true, heroLeap = true}
local cache, tracks = {}, {}
local function animatorOf(m)
	local h = m:FindFirstChildOfClass("Humanoid")
	local a = h:FindFirstChildOfClass("Animator"); if not a then a = Instance.new("Animator"); a.Parent = h end
	return a
end
local function track(n, key)
	cache[n] = cache[n] or {}
	if not cache[n][key] then
		local a = Instance.new("Animation"); a.AnimationId = ANIM[key]
		local tr = animatorOf(C[n]):LoadAnimation(a); tr.Looped = not NOLOOP[key]; cache[n][key] = tr
	end
	return cache[n][key]
end
local function play(n, key, speed, fade)
	local cur = tracks[n]
	if cur and cur.key == key then return cur.tr end
	if cur then cur.tr:Stop(fade or 0.12) end
	local tr = track(n, key)
	tr:Play(fade or 0.12); tr:AdjustSpeed((speed or 1) * SPEED)
	tracks[n] = {key = key, tr = tr}
	return tr
end
do
	local list = {}
	for _, id in pairs(ANIM) do local a = Instance.new("Animation"); a.AnimationId = id; table.insert(list, a) end
	pcall(function() ContentProvider:PreloadAsync(list) end)
	for n in pairs(C) do for k in pairs(ANIM) do track(n, k) end end
end

----------------------------------------------------------------- device tags (floating weight numbers)
local TAGS, TAGSCALE, popT = {}, {}, {}
local BASE = 2.1
local BASE_W = 5.4
for n, m in pairs(C) do
	local tg = m:WaitForChild("LifeTag"); TAGS[n] = tg
	tg.Size = UDim2.fromScale(BASE_W, BASE)
	local num = tg.Num
	num.TextScaled = false; num.TextWrapped = false; num.TextSize = 100
	num.AnchorPoint = Vector2.new(0.5, 0.5); num.Position = UDim2.fromScale(0.5, 0.5); num.Size = UDim2.fromOffset(300, 110)
	local us = Instance.new("UIScale"); us.Parent = num; TAGSCALE[n] = us
end
local function tagStyle(n, style)
	local num = TAGS[n].Num; local st = num:FindFirstChildOfClass("UIStroke"); local g = num:FindFirstChildOfClass("UIGradient")
	if style == "red" then
		num.TextColor3 = Color3.fromRGB(255, 76, 76); num.TextTransparency = 0; st.Color = Color3.fromRGB(115, 14, 14); st.Transparency = 0; g.Enabled = false
	elseif style == "gold" then
		num.TextColor3 = Color3.fromRGB(255, 214, 86); num.TextTransparency = 0; st.Color = Color3.fromRGB(130, 68, 0); st.Transparency = 0; g.Enabled = false
	elseif style == "amber" then
		num.TextColor3 = Color3.fromRGB(255, 168, 72); num.TextTransparency = 0; st.Color = Color3.fromRGB(110, 48, 0); st.Transparency = 0; g.Enabled = false
	elseif style == "dark" then
		num.TextColor3 = Color3.fromRGB(78, 82, 92); num.TextTransparency = 0.4; st.Transparency = 0.8; g.Enabled = false
	else
		num.TextColor3 = Color3.new(1, 1, 1); num.TextTransparency = 0; st.Color = Color3.fromRGB(40, 60, 120); st.Transparency = 0.15; g.Enabled = true
	end
end
local function setLives(n, v, pop, t) TAGS[n].Num.Text = tostring(v); if pop then popT[n] = t end end

local fx = Instance.new("Folder"); fx.Name = "CineFX"; fx.Parent = workspace
local function tagAnchor(n, pos)
	local a = fx:FindFirstChild("Anchor_" .. n)
	if not pos then TAGS[n].Adornee = C[n].FaceHead; TAGS[n].StudsOffset = V(0, 1.9, 0); return end
	if not a then a = Instance.new("Part"); a.Name = "Anchor_" .. n; a.Anchored = true; a.CanCollide = false; a.CanQuery = false; a.Transparency = 1; a.Size = V(0.2, 0.2, 0.2); a.Parent = fx end
	a.Position = pos; TAGS[n].Adornee = a; TAGS[n].StudsOffset = V(0, 0, 0)
end

local PARK = V(0, -300, 0)
local function show(list)
	local keep = {}; for _, n in ipairs(list) do keep[n] = true end
	for n, m in pairs(C) do
		TAGS[n].Enabled = keep[n] or false
		tagAnchor(n, nil)
		if not keep[n] then m:PivotTo(CFrame.new(PARK + V(#n * 8, 0, 0))) end
	end
end

----------------------------------------------------------------- dynamic props & FX
local streetTether = world:FindFirstChild("StreetTether")
local stormClouds = world.Props:FindFirstChild("StormClouds")
local beaconTip = world.Lighthouse:FindFirstChild("BeaconBeam")

local dockTether = Instance.new("Part")
dockTether.Name = "DockTether"; dockTether.Anchored = true; dockTether.CanCollide = false; dockTether.CanQuery = false
dockTether.Color = Color3.fromRGB(232, 200, 126); dockTether.Material = Enum.Material.Fabric; dockTether.Transparency = 1
dockTether.Parent = fx

local function connectLine(linePart, pA, pB, showLine)
	if not linePart then return end
	linePart.Transparency = showLine and 0 or 1
	if showLine then
		local len = math.max(0.2, (pB - pA).Magnitude)
		linePart.Size = V(0.14, 0.14, len)
		linePart.CFrame = look((pA + pB) / 2, pB)
	end
end

local function emitter(kind)
	local e = Instance.new("ParticleEmitter"); e.Rate = 0; e.TimeScale = SPEED; e.LightInfluence = 0.35
	if kind == "sparkle" then
		e.Texture = "rbxasset://textures/particles/sparkles_main.dds"; e.Color = ColorSequence.new(Color3.fromRGB(255, 224, 118)); e.LightEmission = 0.55
		e.Size = NumberSequence.new({NumberSequenceKeypoint.new(0, 0.35), NumberSequenceKeypoint.new(1, 0)}); e.Speed = NumberRange.new(5, 11)
		e.SpreadAngle = Vector2.new(180, 180); e.Lifetime = NumberRange.new(0.45, 0.95); e.Drag = 3.5; e.LightInfluence = 0
	elseif kind == "dust" then
		e.Texture = "rbxasset://textures/particles/smoke_main.dds"; e.Color = ColorSequence.new(Color3.fromRGB(220, 210, 195)); e.LightEmission = 0.1
		e.Size = NumberSequence.new({NumberSequenceKeypoint.new(0, 0.9), NumberSequenceKeypoint.new(1, 2.2)})
		e.Transparency = NumberSequence.new({NumberSequenceKeypoint.new(0, 0.25), NumberSequenceKeypoint.new(1, 1)})
		e.Speed = NumberRange.new(4, 10); e.SpreadAngle = Vector2.new(80, 80); e.Acceleration = V(0, -14, 0); e.Lifetime = NumberRange.new(0.5, 1.0); e.Drag = 2
	elseif kind == "snap" then
		e.Texture = "rbxasset://textures/particles/sparkles_main.dds"; e.Color = ColorSequence.new(Color3.fromRGB(255, 192, 92)); e.LightEmission = 0.7
		e.Size = NumberSequence.new({NumberSequenceKeypoint.new(0, 0.28), NumberSequenceKeypoint.new(1, 0)}); e.Speed = NumberRange.new(8, 16)
		e.SpreadAngle = Vector2.new(180, 180); e.Lifetime = NumberRange.new(0.25, 0.55); e.Drag = 4; e.LightInfluence = 0
	end
	return e
end
local function burst(pos, kind, n)
	local p = Instance.new("Part"); p.Anchored = true; p.CanCollide = false; p.CanQuery = false; p.Transparency = 1; p.Size = V(1, 1, 1); p.Position = pos; p.Parent = fx
	local e = emitter(kind); e.EmissionDirection = Enum.NormalId.Top; e.Parent = p; e:Emit(n or 30)
	Debris:AddItem(p, 3.5 / SPEED)
end
local fired = {}
local function once(key, fn) if not fired[key] then fired[key] = true; fn() end end

-- Slanted storm rain box following camera
local rainPart = Instance.new("Part"); rainPart.Anchored = true; rainPart.CanCollide = false; rainPart.CanQuery = false; rainPart.Transparency = 1
rainPart.Size = V(76, 1, 76); rainPart.Parent = fx
local rain = Instance.new("ParticleEmitter"); rain.Shape = Enum.ParticleEmitterShape.Box; rain.ShapeStyle = Enum.ParticleEmitterShapeStyle.Volume
rain.EmissionDirection = Enum.NormalId.Bottom; rain.Rate = 480; rain.Lifetime = NumberRange.new(0.8, 1.2); rain.Speed = NumberRange.new(38, 46)
rain.Size = NumberSequence.new(0.08); rain.Squash = NumberSequence.new(2.2); rain.Color = ColorSequence.new(Color3.fromRGB(205, 224, 248))
rain.Transparency = NumberSequence.new(0.35); rain.LightEmission = 0.25; rain.Acceleration = V(-16, -24, 4)
rain.Texture = "rbxasset://textures/particles/sparkles_main.dds"; rain.TimeScale = SPEED; rain.Enabled = false; rain.Parent = rainPart

local function setClouds(alpha) -- 0 = hidden, 1 = dark storm clouds visible
	if not stormClouds then return end
	for _, cl in ipairs(stormClouds:GetChildren()) do
		cl.Transparency = lerp(1, 0.14, clamp01(alpha))
	end
end

----------------------------------------------------------------- grade & storm mood
local grade = Lighting:FindFirstChild("Grade")
local atm = Lighting:FindFirstChildOfClass("Atmosphere")
local dof = Lighting:FindFirstChildOfClass("DepthOfFieldEffect")
local function setDOF(on, focus, radius) if dof then dof.Enabled = on; if on then dof.FocusDistance = focus or 10; dof.InFocusRadius = radius or 4; dof.FarIntensity = 0.35 end end end
local BASE_CLOCK = 16.9
local STORM_FROM, STORM_TO = 21.0, 39.6
local function gradeAt(t)
	if not grade then return end
	local storm = smooth((t - STORM_FROM) / 1.4) * (1 - smooth((t - STORM_TO) / 2.2))
	local flash = 0
	if (t > 21.55 and t < 21.75) or (t > 28.10 and t < 28.28) then flash = 0.45 end
	grade.Saturation = 0.12 - 0.52 * storm
	grade.Brightness = 0.02 - 0.16 * storm + flash
	grade.Contrast = 0.12 + 0.14 * storm
	grade.TintColor = Color3.fromRGB(255, 244, 232):Lerp(Color3.fromRGB(162, 188, 224), storm)
	Lighting.ClockTime = BASE_CLOCK - 1.2 * storm + 0.9 * smooth((t - 41.8) / 4.5)
	if atm then atm.Density = lerp(0.28, 0.48, storm) end
	if beaconTip then
		local ang = t * 0.45
		beaconTip.Position = V(44 + math.cos(ang) * 32, 23, -28 + math.sin(ang) * 32)
	end
	setClouds(storm)
	rain.Enabled = storm > 0.25
end

----------------------------------------------------------------- captions + slate
local gui = Instance.new("ScreenGui"); gui.IgnoreGuiInset = true; gui.ResetOnSpawn = false; gui.DisplayOrder = 10; gui.Parent = player.PlayerGui
local cap = Instance.new("TextLabel"); cap.AnchorPoint = Vector2.new(0.5, 0.5); cap.Position = UDim2.fromScale(0.5, 0.64); cap.Size = UDim2.fromScale(0.32, 0.075)
cap.BackgroundTransparency = 1; cap.Font = Enum.Font.GothamBlack; cap.TextScaled = true; cap.RichText = true; cap.TextColor3 = Color3.new(1, 1, 1); cap.Text = ""; cap.Parent = gui
local cst = Instance.new("UIStroke"); cst.Thickness = 3.5; cst.Parent = cap
local black = Instance.new("Frame"); black.Size = UDim2.fromScale(1, 1); black.BackgroundColor3 = Color3.new(0, 0, 0); black.BorderSizePixel = 0; black.Visible = false; black.Parent = gui
local cd = Instance.new("TextLabel"); cd.Size = UDim2.fromScale(1, 0.25); cd.Position = UDim2.fromScale(0, 0.375); cd.BackgroundTransparency = 1; cd.Font = Enum.Font.GothamBlack
cd.TextScaled = true; cd.TextColor3 = Color3.new(1, 1, 1); cd.Text = ""; cd.Parent = black
local CAPS = require(game.ReplicatedStorage:WaitForChild("CineCaps"))
local function capAt(t)
	if not SHOW_CAPS or t < 0 or t > END_T - 0.5 then return "", 0 end
	local idx = 0
	for i, c in ipairs(CAPS) do if c[1] <= t then idx = i else break end end
	if idx == 0 then return "", 0 end
	return (CAPS[idx][2]:gsub("(%u[%u%-']+)", '<font color="#FFE14D">%1</font>')), t - CAPS[idx][1]
end

----------------------------------------------------------------- SHOTS
local shots = {}
local function shot(t0, enter, update) table.insert(shots, {t0 = t0, enter = enter, update = update}) end

local STREET_BOLLARD_TOP = V(-3, 4.07, 6.2)
local STORM_POST_TOP = V(34, 4.15, 4.2)

-- Shot 1 (0.00 - 3.39): Hook aerial establishing over town, street, dock & lighthouse
shot(0.0, function()
	show({"Noah", "Cole", "Dad", "Kid1", "Kid2", "Townsfolk"})
	connectLine(dockTether, STORM_POST_TOP, STORM_POST_TOP, false)
	play("Dad", "walk", 0.7); face("Dad", "smile"); setLives("Dad", 35); tagStyle("Dad")
	play("Townsfolk", "walk", 0.9); face("Townsfolk", "smile"); setLives("Townsfolk", 45); tagStyle("Townsfolk")
	play("Kid2", "walk", 1.0); face("Kid2", "smile"); setLives("Kid2", 30); tagStyle("Kid2")
	play("Kid1", "floatPanic", 0.9); face("Kid1", "shocked"); setLives("Kid1", 15); tagStyle("Kid1")
	play("Cole", "laughPoint", 1.0); face("Cole", "laugh"); setLives("Cole", 20); tagStyle("Cole")
	play("Noah", "sit", 1.0); face("Noah", "smile"); setLives("Noah", 100); tagStyle("Noah", "gold")
	put("Kid1", -14, -7.5, 180, 7.6)
	tagAnchor("Kid1", V(-14, 10.6, -5.8))
	put("Noah", 47.45, 0, -90, 4.55)
	setDOF(false)
end, function(t, lt, d)
	put("Dad", -26 + 1.8 * lt, 1.5, -90)
	put("Townsfolk", -34 + 2.4 * lt, -2.5, -90)
	put("Kid2", -12 + 2.2 * lt, 3.0, -90)
	put("Cole", -3, 5.2, 180, 7.2 + math.sin(lt * 2.5) * 0.25)
	connectLine(streetTether, STREET_BOLLARD_TOP, C.Cole.LowerTorso.Position, true)
	cam.FieldOfView = 56
	cam.CFrame = camPath(V(-46, 30, 46), V(-10, 14, 24), V(8, 7, -4), V(18, 9, -8), smooth(lt / d))
end)

-- Shot 2 (3.39 - 5.44): "Hit zero, and you float away."
shot(3.39, function()
	show({"Kid2", "Townsfolk"})
	connectLine(streetTether, STREET_BOLLARD_TOP, STREET_BOLLARD_TOP, false)
	connectLine(dockTether, STORM_POST_TOP, STORM_POST_TOP, false)
	play("Kid2", "idle", 1.0); face("Kid2", "smile"); setLives("Kid2", 10); tagStyle("Kid2")
	play("Townsfolk", "walk", 0.8); face("Townsfolk", "shocked"); setLives("Townsfolk", 45); tagStyle("Townsfolk")
	put("Kid2", -12, 1.5, 180)
	put("Townsfolk", -20, -2.2, -90)
	setDOF(true, 10, 4)
end, function(t, lt, d)
	local lift = 0
	if t >= 3.52 then
		once("k2_zero", function()
			setLives("Kid2", 0, true, t); tagStyle("Kid2", "red"); face("Kid2", "shocked")
			play("Kid2", "floatPanic", 1.25)
			burst(C.Kid2.HumanoidRootPart.Position, "dust", 22)
		end)
		lift = easeIn((t - 3.95) / 1.4) * 20
	end
	put("Kid2", -12 + math.sin(lt * 3) * 0.4, 1.5, 180 + math.sin(lt * 2.2) * 14, groundAt(-12, 1.5) + HIP.Kid2 + lift)
	local hp = headPos("Kid2")
	cam.FieldOfView = 50
	cam.CFrame = camPath(V(-11.5, 5.8, 12.2), V(-11.8, 8.8 + lift * 0.55, 13.0), hp + V(0, 0.8, 0), hp + V(0, 1.0, 0), smooth(lt / d))
end)

-- Shot 3 (5.44 - 7.95): "Kids skip chores and stick to the ceiling."
shot(5.44, function()
	show({"Kid1", "Townsfolk"})
	connectLine(streetTether, STREET_BOLLARD_TOP, STREET_BOLLARD_TOP, false)
	play("Kid1", "floatPanic", 0.9); face("Kid1", "shocked"); setLives("Kid1", 15); tagStyle("Kid1")
	play("Townsfolk", "point", 0.9); face("Townsfolk", "smile"); setLives("Townsfolk", 45); tagStyle("Townsfolk")
	put("Kid1", -14, -7.5, 180, 7.6)
	tagAnchor("Kid1", V(-14, 10.6, -5.6))
	put("Townsfolk", -18.5, -2.0, yawTo(-18.5, -2.0, -14, -7.5))
	setDOF(true, 11, 5)
end, function(t, lt, d)
	put("Kid1", -14, -7.5, 180 + math.sin(lt * 3.1) * 8, 7.6 + math.sin(lt * 4) * 0.14)
	tagAnchor("Kid1", V(-14, 10.6 + math.sin(lt * 4) * 0.14, -5.6))
	cam.FieldOfView = 48
	cam.CFrame = camPath(V(-13.2, 6.2, 6.8), V(-14.2, 7.0, 2.5), V(-14, 8.8, -7.2), V(-14, 9.2, -7.2), smooth(lt / d))
end)

-- Shot 4 (7.95 - 10.04): "Dads tie bricks to their shoes."
shot(7.95, function()
	show({"Dad"})
	connectLine(streetTether, STREET_BOLLARD_TOP, STREET_BOLLARD_TOP, false)
	play("Dad", "walk", 0.72); face("Dad", "smile"); setLives("Dad", 35); tagStyle("Dad")
	setDOF(true, 8.5, 4)
end, function(t, lt, d)
	local dx = -24 + 2.4 * lt
	put("Dad", dx, 1.5, -90)
	cam.FieldOfView = 50
	cam.CFrame = camPath(V(dx - 0.5, 3.8, 9.2), V(dx + 0.8, 5.4, 8.5), V(dx + 0.3, 3.2, 1.5), V(dx + 0.2, 5.3, 1.5), smooth(lt / d))
end)

-- Shot 5 (10.04 - 12.90): "Cole, the coolest kid, laughs from twenty."
shot(10.04, function()
	show({"Cole", "Kid2"})
	play("Cole", "laughPoint", 1.0); face("Cole", "laugh"); setLives("Cole", 20); tagStyle("Cole")
	play("Kid2", "cheer", 0.9); face("Kid2", "smile"); setLives("Kid2", 30); tagStyle("Kid2")
	put("Kid2", -8.5, 3.8, yawTo(-8.5, 3.8, -3, 5.2))
	setDOF(false)
end, function(t, lt, d)
	local y = 7.4 + math.sin(lt * 2.8) * 0.3
	put("Cole", -3, 5.2, 180 + math.sin(lt * 1.4) * 12, y)
	connectLine(streetTether, STREET_BOLLARD_TOP, C.Cole.LowerTorso.Position, true)
	if t >= 11.88 then once("cole_20", function() setLives("Cole", 20, true, t); tagStyle("Cole", "gold") end) end
	cam.FieldOfView = 50
	cam.CFrame = camPath(V(-6.8, 7.8, 14.5), V(1.5, 8.6, 13.8), V(-3, 7.8, 5.0), V(-2.5, 8.4, 5.0), smooth(lt / d))
end)

-- Shot 6 (12.90 - 15.90): "Noah stayed at one hundred. Never broke one."
shot(12.90, function()
	show({"Noah"})
	connectLine(streetTether, STREET_BOLLARD_TOP, STREET_BOLLARD_TOP, false)
	play("Noah", "idle", 1.0); face("Noah", "smile"); setLives("Noah", 100); tagStyle("Noah", "gold")
	put("Noah", 40, 0, 180)
	setDOF(true, 9, 3.5)
end, function(t, lt, d)
	if t >= 13.60 then once("noah_100", function() setLives("Noah", 100, true, t); burst(headPos("Noah") + V(0, 1.8, 0), "sparkle", 20) end) end
	local hp = headPos("Noah")
	local f = C.Noah.FaceHead.CFrame.LookVector
	cam.FieldOfView = 46
	cam.CFrame = camPath(hp + f * 9.5 + V(0.8, 0.8, 0), hp + f * 6.2 + V(0.3, 1.0, 0), hp + V(0, 0.8, 0), hp + V(0, 1.1, 0), smooth(lt / d))
end)

-- Shot 7 (15.90 - 17.54): "Cole called him Anchor."
shot(15.90, function()
	show({"Noah", "Cole"})
	connectLine(streetTether, STREET_BOLLARD_TOP, STREET_BOLLARD_TOP, false)
	play("Noah", "idle", 1.0); face("Noah", "sad"); setLives("Noah", 100); tagStyle("Noah", "gold")
	play("Cole", "laughPoint", 1.1); face("Cole", "laugh"); setLives("Cole", 20); tagStyle("Cole")
	put("Noah", 27, 0.5, yawTo(27, 0.5, 21, 1.8))
	setDOF(true, 11, 5)
end, function(t, lt, d)
	put("Cole", 21, 1.8, yawTo(21, 1.8, 27, 0.5), 6.2 + math.sin(lt * 3) * 0.25)
	cam.FieldOfView = 48
	cam.CFrame = camPath(V(30.8, 6.2, -1.6), V(29.8, 6.1, -1.0), V(22, 6.2, 1.5), V(21.5, 6.3, 1.6), smooth(lt / d))
end)

-- Shot 8 (17.54 - 21.13): "Noah kept one promise — waiting on the dock for Dad."
shot(17.54, function()
	show({"Noah"})
	play("Noah", "sit", 1.0); face("Noah", "sad"); setLives("Noah", 100); tagStyle("Noah", "gold")
	put("Noah", 47.45, 0, -90, 4.55)
	setDOF(true, 11, 6)
end, function(t, lt, d)
	cam.FieldOfView = 50
	cam.CFrame = camPath(V(38.0, 8.2, 8.5), V(41.8, 6.8, 5.2), V(47.2, 6.2, 0), V(48.0, 6.2, -2.5), smooth(lt / d))
end)

-- Shot 9 (21.13 - 22.86): "Then a storm hit the bay."
shot(21.13, function()
	show({"Noah"})
	play("Noah", "idle", 1.0); face("Noah", "shocked"); setLives("Noah", 100); tagStyle("Noah", "gold")
	put("Noah", 45, -1.0, -45)
	setDOF(false)
end, function(t, lt, d)
	cam.FieldOfView = 58
	local cf = camPath(V(16, 11, 36), V(22, 14, 29), V(42, 16, -14), V(43, 18, -18), smooth(lt / d))
	if t >= 21.32 and t <= 22.2 then cf = shake(cf, 0.28, t) end
	cam.CFrame = cf
end)

-- Shot 10 (22.86 - 26.33): "Cole snuck out to film it, breaking his last promise."
shot(22.86, function()
	show({"Cole"})
	play("Cole", "point", 0.9); face("Cole", "laugh"); setLives("Cole", 20); tagStyle("Cole")
	setDOF(false)
end, function(t, lt, d)
	local y = 5.4 + math.sin(lt * 4.5) * 0.22
	put("Cole", 34, 2.2, 162, y)
	connectLine(dockTether, STORM_POST_TOP, C.Cole.LowerTorso.Position, true)
	if t >= 24.94 then once("cole_warn", function() face("Cole", "shocked"); tagStyle("Cole", "red"); setLives("Cole", 5, true, t) end) end
	local hp = headPos("Cole")
	cam.FieldOfView = 48
	cam.CFrame = shake(camPath(V(31.2, 6.4, 12.6), V(32.4, 6.6, 10.2), hp + V(0, 0.3, 0), hp + V(0, 0.7, 0), smooth(lt / d)), 0.08, t, 14)
end)

-- Shot 11 (26.33 - 30.03): "His tag hit zero. His tether snapped. He shot up."
shot(26.33, function()
	show({"Cole"})
	play("Cole", "idle", 1.0); face("Cole", "shocked"); setLives("Cole", 5); tagStyle("Cole", "red")
	setDOF(false)
end, function(t, lt, d)
	local snapped = t >= 28.14
	local y = 5.6 + math.sin(lt * 5) * 0.2
	local amp = 0.08
	if t >= 26.90 then
		once("cole_0", function() setLives("Cole", 0, true, t); tagStyle("Cole", "red"); face("Cole", "scared"); play("Cole", "floatPanic", 1.2) end)
	end
	if snapped then
		once("tether_snap", function() burst(STORM_POST_TOP, "snap", 32); burst(C.Cole.LowerTorso.Position, "snap", 22) end)
		amp = 0.35 * (1 - smooth((t - 28.14) / 0.8))
	end
	if t >= 28.90 then
		local u = easeIn((t - 28.90) / 1.1)
		y = lerp(5.8, 43.0, u)
	end
	local x = 34 + (snapped and lerp(0, 3.0, clamp01((t - 28.14) / 1.5)) or 0)
	local z = 2.2 + (snapped and lerp(0, -10.5, clamp01((t - 28.14) / 1.5)) or 0)
	put("Cole", x, z, 180 + (snapped and (t - 28.14) * 90 or 0), y)
	connectLine(dockTether, STORM_POST_TOP, C.Cole.LowerTorso.Position, not snapped)
	local hp = headPos("Cole")
	cam.FieldOfView = 52
	local cf = camPath(V(31.5, 6.2, 11.8), V(31.0, 9.5, 16.5), hp + V(0, 0.5, 0), hp + V(0, 0.4, 0), smooth(lt / d))
	cam.CFrame = shake(cf, amp, t)
end)

-- Shot 12 (30.03 - 32.72): "Everyone clung down, too light to move."
shot(30.03, function()
	show({"Dad", "Kid2", "Townsfolk"})
	connectLine(dockTether, STORM_POST_TOP, STORM_POST_TOP, false)
	for _, n in ipairs({"Dad", "Kid2", "Townsfolk"}) do play(n, "clingBrace", 1.1); face(n, "scared"); tagStyle(n) end
	setLives("Dad", 35); setLives("Kid2", 30); setLives("Townsfolk", 45)
	put("Dad", 18.5, 1.8, -110)
	put("Kid2", 22.0, -0.5, -100)
	put("Townsfolk", 25.0, 2.2, -125)
	setDOF(false)
end, function(t, lt, d)
	cam.FieldOfView = 50
	cam.CFrame = shake(camPath(V(16.5, 5.2, 11.2), V(26.5, 5.4, 10.6), V(20.5, 4.4, 1.2), V(23.5, 4.6, 1.0), smooth(lt / d)), 0.14, t, 18)
end)

-- Shot 13 (32.72 - 34.69): "Noah couldn't reach — too heavy."
shot(32.72, function()
	show({"Noah", "Cole"})
	connectLine(dockTether, STORM_POST_TOP, STORM_POST_TOP, false)
	play("Noah", "idle", 1.0); face("Noah", "sad"); setLives("Noah", 100); tagStyle("Noah", "gold")
	play("Cole", "floatPanic", 1.3); face("Cole", "scared"); setLives("Cole", 0); tagStyle("Cole", "red")
	put("Noah", 40, -1.5, yawTo(40, -1.5, 37, -10))
	setDOF(false)
end, function(t, lt, d)
	put("Cole", 37 + math.sin(lt * 3) * 0.8, -10, 180, 42.5 + math.sin(lt * 2.5) * 0.9)
	cam.FieldOfView = 58
	cam.CFrame = shake(camPath(V(43, 4.2, 8.8), V(42, 4.8, 7.6), V(39.5, 7.5, -2.5), V(38.0, 28.0, -9.0), smooth(lt / d)), 0.08, t, 12)
end)

-- Shot 14 (34.69 - 37.02): "He whispered, 'I'm done waiting, Dad.'"
shot(34.69, function()
	show({"Noah"})
	play("Noah", "idle", 1.0); face("Noah", "sad"); setLives("Noah", 100); tagStyle("Noah", "gold")
	put("Noah", 40, -1.5, 160)
	setDOF(true, 5.2, 2.2)
end, function(t, lt, d)
	if t >= 35.74 then once("noah_det", function() face("Noah", "determined") end) end
	if t >= 36.02 then once("noah_glow", function() burst(headPos("Noah") + V(0, 1.9, 0), "sparkle", 26) end) end
	local hp = headPos("Noah")
	local f = C.Noah.FaceHead.CFrame.LookVector
	cam.FieldOfView = 42
	cam.CFrame = camPath(hp + f * 5.6 + V(0.3, 0.3, 0), hp + f * 4.3 + V(0.1, 0.5, 0), hp + V(0, 0.4, 0), hp + V(0, 0.55, 0), smooth(lt / d))
end)

-- Shot 15 (37.02 - 39.93): "At forty, he leapt the lighthouse and caught Cole."
shot(37.02, function()
	show({"Noah", "Cole"})
	play("Noah", "idle", 1.0); face("Noah", "determined"); setLives("Noah", 100); tagStyle("Noah", "gold")
	play("Cole", "floatPanic", 1.3); face("Cole", "scared"); setLives("Cole", 0); tagStyle("Cole", "red")
	put("Noah", 44, -22.5, yawTo(44, -22.5, 37, -10), 28.0 + HIP.Noah)
	setDOF(false)
end, function(t, lt, d)
	local startP = V(44, 28.0 + HIP.Noah, -22.2)
	local catchP = V(37.5, 41.2, -10.0)
	local coleP = catchP + V(-1.4, 0.3, 0.6)
	if t >= 37.12 then
		once("noah_40", function() setLives("Noah", 40, true, t); tagStyle("Noah", "amber"); burst(headPos("Noah") + V(0, 1.9, 0), "sparkle", 34) end)
	end
	if t < 37.84 then
		put("Noah", startP.X, startP.Z, yawTo(startP.X, startP.Z, catchP.X, catchP.Z), startP.Y)
		put("Cole", coleP.X, coleP.Z, 180, coleP.Y + math.sin(lt * 3) * 0.6)
		cam.FieldOfView = 52
		cam.CFrame = camPath(V(48.8, 32.0, -14.8), V(48.0, 33.2, -13.4), startP + V(0, 1.5, 0), startP + V(-0.8, 2.5, 1.5), smooth(lt / 0.82))
	else
		once("noah_leap_anim", function() play("Noah", "heroLeap", 1.05, 0.08) end)
		local u = smooth((t - 37.84) / 0.96)
		local p = startP:Lerp(catchP, u) + V(0, 5.5 * math.sin(math.pi * u), 0)
		local pitch = math.rad(-42 * math.sin(math.pi * u))
		put("Noah", p.X, p.Z, yawTo(startP.X, startP.Z, catchP.X, catchP.Z), p.Y, CFrame.Angles(pitch, 0, 0))
		put("Cole", coleP.X, coleP.Z, 180, coleP.Y)
		local amp = 0
		if t >= 38.78 then
			once("catch_fx", function()
				burst((p + coleP) / 2, "sparkle", 36)
				face("Cole", "shocked"); play("Cole", "idle", 1.0); face("Noah", "smile")
			end)
			amp = 0.25 * (1 - smooth((t - 38.78) / 0.5))
		end
		cam.FieldOfView = 54
		local mid = p:Lerp(coleP, 0.35)
		cam.CFrame = shake(camPath(V(53, 35, -3), V(49, 41, 6), mid, mid, smooth((t - 37.84) / 2.0)), amp, t)
	end
end)

-- Shot 16 (39.93 - 41.98): "Forty brought them both down."
shot(39.93, function()
	show({"Noah", "Cole"})
	play("Noah", "fall", 0.65); face("Noah", "smile"); setLives("Noah", 40); tagStyle("Noah", "amber")
	play("Cole", "idle", 0.9); face("Cole", "smile"); setLives("Cole", 0); tagStyle("Cole")
	setDOF(false)
end, function(t, lt, d)
	local u = smooth(lt / (d * 0.85))
	local dockY = groundAt(36, 0) + HIP.Noah
	local nP = V(37.5, 41.0, -10.0):Lerp(V(36.8, dockY, 0), u)
	local cP = nP + V(-2.0, 0.15, 0)
	put("Noah", nP.X, nP.Z, 180, nP.Y)
	put("Cole", cP.X, cP.Z, 180, cP.Y)
	if u >= 0.98 then
		once("soft_land", function()
			play("Noah", "idle"); play("Cole", "idle")
			burst(V(35.8, 2.2, 0), "dust", 24)
		end)
	end
	cam.FieldOfView = 52
	local mid = nP:Lerp(cP, 0.5)
	cam.CFrame = camPath(V(44, 24, 18), V(41, 9, 14), mid + V(0, 1.5, 0), mid + V(0, 1.5, 0), smooth(lt / d))
end)

-- Shot 17 (41.98 - 46.80): Golden sunset payoff pull-back!
shot(41.98, function()
	show({"Noah", "Cole"})
	play("Noah", "sit", 1.0); face("Noah", "smile"); setLives("Noah", 40); tagStyle("Noah", "gold")
	play("Cole", "sit", 1.0); face("Cole", "smile"); setLives("Cole", 0); tagStyle("Cole")
	put("Noah", 47.45, -1.25, -90, 4.55)
	put("Cole", 47.45, 1.25, -90, 4.55)
	setDOF(false)
end, function(t, lt, d)
	cam.FieldOfView = 52
	cam.CFrame = camPath(V(39.2, 7.6, 4.8), V(12.0, 22.0, 32.0), V(47.2, 6.2, -1.5), V(42.0, 14.0, -14.0), smooth(lt / d))
end)

----------------------------------------------------------------- main loop
table.sort(shots, function(a, b) return a.t0 < b.t0 end)
cam.CameraType = Enum.CameraType.Scriptable
local cur = nil
local t0 = os.clock()
local startT = START_AT - (COUNTDOWN + 0.35)
local doneFlag = false

RunService.RenderStepped:Connect(function()
	local t = startT + (os.clock() - t0) * SPEED
	if t < START_AT then
		black.Visible = true
		cd.Text = (t < START_AT - 0.35) and tostring(math.ceil(START_AT - t - 0.35)) or ""
		return
	end
	black.Visible = false
	if t > END_T then if not doneFlag then doneFlag = true; print("CINE_DONE") end; return end
	local i = 1
	for k, s in ipairs(shots) do if s.t0 <= t then i = k end end
	if i ~= cur then
		cur = i
		if shots[i].enter then shots[i].enter() end
		print(string.format("CINE_SHOT %d at %.2f", i, t))
	end
	local s = shots[i]
	local d = (shots[i + 1] and shots[i + 1].t0 or END_T) - s.t0
	s.update(t, t - s.t0, d)
	for n, tg in pairs(TAGS) do if tg.Enabled then TAGSCALE[n].Scale = tg.AbsoluteSize.Y / 110 end end
	for n, pt in pairs(popT) do
		local k = (t - pt) / 0.4
		local sc = (k >= 0 and k < 1) and (1 + 0.7 * (1 - backOut(k))) or 1
		TAGS[n].Size = UDim2.fromScale(BASE_W * sc, BASE * sc)
		if k >= 1 then popT[n] = nil end
	end
	local txt, age = capAt(t)
	cap.Text = txt
	local p = backOut(age / 0.16)
	cap.Size = UDim2.fromScale(0.32 * (1.15 - 0.15 * p), 0.075 * (1.15 - 0.15 * p))
	gradeAt(t)
	rainPart.Position = cam.CFrame.Position + V(0, 22, 0)
end)
